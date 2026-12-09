import { Link } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api } from "./api";
import { partyNumber } from "./partyName";
import { sortParties, partyTitle } from "./parties";
import { message, PartyLink, partyPath, PartyResourceStatus, postParty, TargetIllustration, usePartyResource } from "./starboardParties";
import type { StarboardParty } from "./starboardParties";

function inviteNumber(value: string) {
  return partyNumber(value) ?? value.trim().match(/^P(\d{1,7})$/i)?.[1] ?? null;
}

const views = ["Discover", "My Region", "My Matches"] as const;
const loadParties = async () => {
  const response = await api("/api/parties?status=open");
  return sortParties(response.parties as StarboardParty[]);
};

export function StarboardJoin() {
  const data = usePartyResource(loadParties);
  const [tab, setTab] = useState<(typeof views)[number]>("Discover");
  const [status, setStatus] = useState("");
  const [query, setQuery] = useState("");
  const [invite, setInvite] = useState(false);
  const [code, setCode] = useState("");
  const [chosen, setChosen] = useState<StarboardParty | null>(null);
  const [accepted, setAccepted] = useState(false);
  const [role, setRole] = useState("contributor");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const detailId = chosen?.id;
  const inviteInput = useRef<HTMLInputElement>(null);
  const detailHeading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (detailId) detailHeading.current?.focus();
  }, [detailId]);

  async function open(id: string | number) {
    setBusy(true);
    setError("");
    setChosen(null);
    setAccepted(false);
    setRole("contributor");
    try {
      const { party } = await api(partyPath(id));
      setChosen(party);
    } catch (err) {
      setError(message(err, "Could not open the party."));
    } finally {
      setBusy(false);
    }
  }

  async function join(event: FormEvent) {
    event.preventDefault();
    if (!chosen || data.error || !navigator.onLine) return;
    setBusy(true);
    setError("");
    try {
      const result = await postParty(`${partyPath(chosen.id)}/join`, { accept_terms: accepted, role });
      setChosen({ ...chosen, my_join_status: result.status, my_role: result.role });
      data.refresh();
    } catch (err) {
      setError(message(err, "Could not join the party."));
    } finally {
      setBusy(false);
    }
  }

  const loadDetail = useCallback(() => {
    if (!detailId || !navigator.onLine) return;
    void api(partyPath(detailId)).then(({ party }) => {
      setChosen((current) => current?.id === detailId ? party : current);
    }).catch((err) => setError(message(err, "Could not refresh join status.")));
  }, [detailId]);

  const shown = data.data?.filter((party) => (!status || status === party.status) &&
    `${partyTitle(party)} ${party.target?.name || ""}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));

  return <main className="sb-page sb-party-page" data-testid="starboard-join">
    <header><h1>Join a Star Party</h1><p>Find an imaging session or open a party by invitation.</p></header>
    <div className="sb-join-toolbar">
      <div className="sb-view-tabs" role="group" aria-label="Discovery view">{views.map((view) =>
        <button key={view} className="sb-button" aria-pressed={tab === view} onClick={() => setTab(view)}>{view}</button>)}</div>
      <button className="sb-button" aria-expanded={invite} aria-controls="sb-invite" onClick={() => {
        setInvite(!invite);
        if (!invite) requestAnimationFrame(() => inviteInput.current?.focus());
      }}>Enter Invite Code</button>
    </div>
    <form id="sb-invite" className="sb-party-panel sb-inline-form" hidden={!invite} onSubmit={(event) => {
      event.preventDefault();
      const id = inviteNumber(code);
      if (id) void open(id);
    }}>
      <label>Party number or invite<input ref={inviteInput} value={code} onChange={(event) => setCode(event.target.value)} /></label>
      <button className="sb-button sb-primary" disabled={busy || !inviteNumber(code)}>Open party</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {busy && <p role="status">Contacting Star Party…</p>}
    {chosen && <section className="sb-party-panel sb-join-detail">
      <h2 ref={detailHeading} tabIndex={-1}>{partyTitle(chosen)}</h2>
      {chosen.my_join_status === "active" || chosen.is_member ? <>
        <p>Joined{chosen.my_role === "spectator" ? " as a spectator" : ""}.</p>
        <PartyLink party={chosen}>Open party</PartyLink>
      </> : chosen.my_join_status === "pending" ? <>
        <p role="status">Request pending host approval.</p>
        <button className="sb-button" onClick={loadDetail}>Check join status</button>
      </> : chosen.status === "closed" ? <p>This party has ended.</p>
        : !chosen.viewer_signed_in ? <Link className="sb-button" href="/login">Sign in to join</Link>
          : <form onSubmit={join}>
            {chosen.my_join_status === "denied" && <p>The host declined your previous request.</p>}
            {chosen.join_approval && <p>Host approval is required to join.</p>}
            {chosen.terms?.voting_policy && <p>Voting: {chosen.terms.voting_policy}</p>}
            {chosen.terms?.acquisition_policy && <p>Acquisition: {chosen.terms.acquisition_policy}</p>}
            {chosen.terms?.export_policy && <p>Export: {chosen.terms.export_policy}</p>}
            <label htmlFor="sb-join-role">Join as</label>
            <select id="sb-join-role" value={role} onChange={(event) => setRole(event.target.value)}>
              <option value="contributor">Contributor</option><option value="spectator">Spectator</option>
            </select>
            {chosen.terms?.must_accept && <label className="sb-check"><input type="checkbox" checked={accepted} onChange={(event) => setAccepted(event.target.checked)} required /> I accept the party terms</label>}
            <button className="sb-button sb-primary" disabled={busy || !!data.error || (chosen.terms?.must_accept && !accepted)}>{chosen.join_approval ? "Request to join" : "Join party"}</button>
          </form>}
      <button className="sb-button" onClick={() => setChosen(null)}>Close details</button>
    </section>}
    <div className="sb-join-grid">
      <aside className="sb-party-panel">
        <h2>Filters</h2>
        <label>Party or target<input type="search" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        <label htmlFor="sb-session-filter">Session status</label>
        <select id="sb-session-filter" value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">All open sessions</option><option value="live">Live</option><option value="voting">Voting</option>
        </select>
        <p className="sb-meta">Distance and equipment compatibility filters are unavailable.</p>
      </aside>
      <section className="sb-party-list" aria-label={tab}>
        {tab === "Discover" ? <>
          <PartyResourceStatus {...data} />
          {!data.error && shown?.length === 0 && <p role="status">{data.data?.length ? "No parties match these filters." : "No open parties to discover."}</p>}
          {shown?.map((party) => <article className="sb-discovery-row" key={party.id}>
            <TargetIllustration name={party.target?.name || ""} />
            <div><h2>{partyTitle(party)}</h2>
              <p className="sb-meta">{party.target?.name && <>{party.target.name} · </>}
                {data.error ? "Status unavailable" : party.status === "live" ? <span className="sb-good">● Live</span> : "Voting"}
                {typeof party.member_count === "number" && <> · {party.member_count} participants</>}</p>
            </div>
            <p className="sb-meta">Compatibility unknown</p>
            <button className="sb-button sb-primary" disabled={busy || !!data.error} onClick={() => void open(party.id)}>
              {party.is_member ? "Joined" : party.my_join_status === "pending" ? "Request pending" : party.join_approval ? "View request options" : "View party"}
            </button>
          </article>)}
        </> : <div className="sb-party-panel"><h2>{tab}</h2><p>{tab === "My Region"
          ? "Regional discovery is unavailable. Browse open sessions in Discover."
          : "Equipment matching is unavailable. Browse open sessions in Discover."}</p></div>}
      </section>
    </div>
  </main>;
}
