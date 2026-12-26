import { Link, useLocalSearchParams } from "expo-router";
import { useCallback, useState } from "react";
import type { FormEvent } from "react";
import { api } from "./api";
import { parseRaDec } from "./coords";
import { partyTitle } from "./parties";
import { message, PartyLink, partyPath, PartyResourceStatus, postParty, TargetIllustration, usePartyResource } from "./starboardParties";
import type { StarboardParty } from "./starboardParties";

export function StarboardVote() {
  const { id } = useLocalSearchParams<{ id?: string }>();
  return id && /^\d+$/.test(id) ? <Ballot key={id} id={id} /> :
    <main className="sb-page sb-party-page"><h1>Target voting</h1><p>Choose a party to open its ballot.</p><Link className="sb-button" href="/party">Star Parties</Link></main>;
}

function Ballot({ id }: { id: string }) {
  const path = partyPath(id);
  const load = useCallback(async () => (await api(path)).party as StarboardParty, [path]);
  const data = usePartyResource(load, 10000);
  const { data: party } = data;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  const [name, setName] = useState("");
  const [ra, setRa] = useState("");
  const [dec, setDec] = useState("");
  const [vetoId, setVetoId] = useState("");
  const [reason, setReason] = useState("");
  const closes = party?.vote_closes_at;
  const deadline = closes ? new Date(/(?:Z|[+-]\d\d:\d\d)$/i.test(closes) ? closes : closes + "Z") : null;
  const voting = party?.status === "voting";
  const expired = !!deadline && deadline.getTime() <= Date.now();
  const canAct = voting && !expired && !busy;
  const hasVoted = party?.nominations.some((candidate) => candidate.mine);

  async function submit(endpoint: string, body: object | undefined, feedback: string, reset?: () => void) {
    if (!canAct) return;
    setBusy(true);
    setError("");
    setResult("");
    try {
      await postParty(`${path}/${endpoint}`, body);
      setResult(feedback);
      reset?.();
    } catch (err) {
      setError(message(err, "Could not update the ballot."));
    } finally {
      data.refresh();
      setBusy(false);
    }
  }

  function nominate(event: FormEvent) {
    event.preventDefault();
    let body: { name: string; ra?: number; dec?: number } = { name: name.trim() };
    if (ra.trim() || dec.trim()) {
      const parsed = parseRaDec(ra, dec);
      if ("error" in parsed) { setError(parsed.error); return; }
      body = { name: name.trim() || `RA ${parsed.ra} Dec ${parsed.dec}`, ...parsed };
    }
    if (body.name.length < 2) { setError("Enter a catalog name or sky coordinates."); return; }
    void submit("nominations", body, "Target nominated.", () => { setName(""); setRa(""); setDec(""); });
  }

  return <main className="sb-page sb-party-page" data-testid="starboard-vote">
    <header><h1>Target voting</h1>{party && <p>{partyTitle(party)}</p>}</header>
    <PartyResourceStatus {...data} />
    {party && <>
      <section className="sb-party-panel sb-ballot-summary">
        <div><h2>{voting ? (expired ? "Deadline reached" : "Voting is open") : "Voting closed"}</h2>
          {deadline && <p>Voting deadline <time dateTime={deadline.toISOString()}>{deadline.toLocaleString()}</time></p>}</div>
        {party.rights?.close_vote && voting ? <button className="sb-button" disabled={!canAct} onClick={() => void submit("close-voting", undefined, "Voting closed.")}>Close voting</button> :
          !voting && <PartyLink party={party}>Open party</PartyLink>}
      </section>
      {error && <p role="alert">{error}</p>}
      {result && <p role="status">{result}</p>}
      <div className="sb-ballot-grid">
        <section className="sb-party-list" aria-labelledby="sb-candidates">
          <h2 id="sb-candidates">Candidate targets</h2>
          {party.nominations.length === 0 && <p role="status">No targets have been nominated.</p>}
          {party.nominations.map((candidate) => {
            const total = Math.max(1, party.nominations.reduce((sum, row) => sum + (row.votes || 0), 0));
            const share = Math.round(((candidate.votes || 0) / total) * 100);
            return <article className="sb-discovery-row sb-vote-row" key={candidate.id}>
            <TargetIllustration name={candidate.name} />
            <div><h2>{candidate.name}</h2>
              <p>{candidate.votes} {candidate.votes === 1 ? "vote" : "votes"}
                {candidate.vetoed ? " · Vetoed" : party.winning_nomination_id === candidate.id ? " · Winner" :
                  voting && candidate.id === party.leading_id && candidate.votes > 0 ? " · Leading" : ""}
                {candidate.mine && " · Your vote"}</p>
              <span className="sb-vote-tally" style={{ ["--share" as string]: `${share}%` }} aria-hidden="true" />;
              {candidate.vetoed && party.vetoes?.filter((veto) => veto.nomination_id === candidate.id).map((veto, index) => <p key={index}>{veto.reason}</p>)}
              {candidate.visibility && <p className="sb-meta">{candidate.visibility.hours_above_30} h above 30° from your location</p>}
            </div>
            {party.rights?.vote && voting && !candidate.vetoed && <button className="sb-button sb-primary" disabled={!canAct || candidate.mine}
              aria-label={`${candidate.mine ? "Your vote" : hasVoted ? "Change vote to" : "Vote for"} ${candidate.name}`}
              onClick={() => void submit("votes", { nomination_id: candidate.id }, `Vote recorded for ${candidate.name}.`)}>{candidate.mine ? "Your vote" : hasVoted ? "Change vote" : "Vote"}</button>}
          </article>;
          })}
          {voting && !party.rights?.vote && <p>Your current access allows you to view the ballot.</p>}
        </section>
        <aside className="sb-party-aside">
          {voting && party.rights?.nominate && <form className="sb-party-panel" onSubmit={nominate}>
            <h2>Nominate a target</h2>
            <label>Catalog name<input value={name} maxLength={120} onChange={(event) => setName(event.target.value)} /></label>
            <details><summary>Manual sky coordinates</summary>
              <label>Right ascension<input value={ra} onChange={(event) => setRa(event.target.value)} /></label>
              <label>Declination<input value={dec} onChange={(event) => setDec(event.target.value)} /></label>
            </details>
            <button className="sb-button" disabled={!canAct}>Add target</button>
          </form>}
          {voting && party.rights?.veto && <form className="sb-party-panel" onSubmit={(event) => {
            event.preventDefault();
            void submit("veto", { nomination_id: Number(vetoId), reason: reason.trim() }, "Veto recorded.", () => { setVetoId(""); setReason(""); });
          }}>
            <h2>Host veto</h2>
            <p>The reason is visible to the party.</p>
            <label htmlFor="sb-veto-target">Candidate</label>
            <select id="sb-veto-target" value={vetoId} onChange={(event) => setVetoId(event.target.value)} required>
              <option value="">Choose a candidate</option>
              {party.nominations.filter((candidate) => !candidate.vetoed).map((candidate) => <option value={candidate.id} key={candidate.id}>{candidate.name}</option>)}
            </select>
            <label>Reason<input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={500} required /></label>
            <button className="sb-button" disabled={!canAct || !vetoId || reason.trim().length < 3}>Veto candidate</button>
          </form>}
        </aside>
      </div>
    </>}
  </main>;
}
