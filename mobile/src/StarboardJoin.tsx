import { Link } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api } from "./api";
import { partyNumber } from "./partyName";
import { rsvpParty, sortParties, partyTitle } from "./parties";
import { formatStartsAt, sessionStartIso } from "./partySchedule";
import { distanceBands, message, PartyLink, partyPath, PartyResourceStatus, postParty, SaveObservingLocation, TargetIllustration, usePartyResource, visibilityLabels } from "./starboardParties";
import type { JoinPartySummary } from "./starboardParties";
import { framingLabel } from "./plainLanguage";
import { currentPlainLanguage } from "./plainLanguageStore";

function inviteNumber(value: string) {
  return partyNumber(value) ?? value.trim().match(/^P(\d{1,7})$/i)?.[1] ?? null;
}

const views = { discover: "Discover", region: "My Region", matches: "My Matches" } as const;
type Discovery = {
  parties: (JoinPartySummary & { distance_band_miles: number | null; compatible: boolean | null })[];
  has_location: boolean;
  has_rig: boolean;
  signed_in: boolean;
};

export function StarboardJoin() {
  const [tab, setTab] = useState<keyof typeof views>("discover");
  const [distance, setDistance] = useState("");
  const [visibility, setVisibility] = useState("");
  const [matching, setMatching] = useState(false);
  const load = useCallback(async (): Promise<Discovery> => {
    const params = new URLSearchParams({ view: tab });
    if (distance) params.set("within", distance);
    if (visibility) params.set("visibility", visibility);
    if (matching) params.set("matching", "true");
    return api(`/api/parties/discover?${params}`);
  }, [tab, distance, visibility, matching]);
  const data = usePartyResource(load);
  const [status, setStatus] = useState("");
  const [query, setQuery] = useState("");
  const [invite, setInvite] = useState(false);
  const [code, setCode] = useState("");
  const [chosen, setChosen] = useState<JoinPartySummary | null>(null);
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
      const { party } = await api(`${partyPath(id)}/join-info`);
      setChosen(party);
    } catch (err) {
      setError(message(err, "Could not open the party."));
    } finally {
      setBusy(false);
    }
  }

  async function join(event: FormEvent) {
    event.preventDefault();
    if (!chosen) return;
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
    if (!detailId) return;
    setError("");
    void api(`${partyPath(detailId)}/join-info`).then(({ party }) => {
      setChosen((current) => current?.id === detailId ? party : current);
    }).catch((err) => setError(message(err, "Could not refresh join status.")));
  }, [detailId]);

  const shown = data.data && sortParties(data.data.parties).filter((party) => (!status || status === party.status) &&
    `${partyTitle(party)} ${party.target?.name || ""}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));

  return <main className="sb-page sb-party-page" data-testid="starboard-join">
    <header><h1>Join a Star Party</h1><p>Find an imaging session or open a party by invitation.</p></header>
    <div className="sb-join-toolbar">
      <div className="sb-view-tabs" role="group" aria-label="Discovery view">{(Object.keys(views) as (keyof typeof views)[]).map((view) =>
        <button key={view} className="sb-button" aria-pressed={tab === view} onClick={() => setTab(view)}>{views[view]}</button>)}</div>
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
            <button className="sb-button sb-primary" disabled={busy || (chosen.terms?.must_accept && !accepted)}>{chosen.join_approval ? "Request to join" : "Join party"}</button>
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
        <label htmlFor="sb-distance-filter">Distance</label>
        <select id="sb-distance-filter" value={distance} onChange={(event) => setDistance(event.target.value)}>
          <option value="">{tab === "region" ? "Within 250 mi (default)" : "Any distance"}</option>
          {distanceBands.map((band) => <option key={band} value={band}>Within {band} mi</option>)}
        </select>
        <label htmlFor="sb-type-filter">Party type</label>
        <select id="sb-type-filter" value={visibility} onChange={(event) => setVisibility(event.target.value)}>
          <option value="">All listed parties</option>
          <option value="public">Public</option><option value="invite">Private I host or joined</option>
        </select>
        <label className="sb-check"><input type="checkbox" checked={tab === "matches" || matching} disabled={tab === "matches"}
          onChange={(event) => setMatching(event.target.checked)} /> Compatible with my active rig</label>
      </aside>
      <section className="sb-party-list" aria-label={views[tab]}>
        <PartyResourceStatus {...data} />
        {!data.error && data.data && (tab === "region" || distance) && !data.data.has_location &&
          <div className="sb-party-panel">
            <p>Save an observing location to find public parties near you.</p>
            {data.data.signed_in ? <SaveObservingLocation onSaved={data.refresh} /> : <Link className="sb-button" href="/login">Sign in</Link>}
          </div>}
        {!data.error && data.data && (tab === "matches" || matching) && !data.data.has_rig &&
          <div className="sb-party-panel">
            <p>Set an active imaging rig to find parties with a similar field of view.</p>
            <Link className="sb-button" href={data.data.signed_in ? "/profile" : "/login"}>{data.data.signed_in ? "Manage rigs" : "Sign in"}</Link>
          </div>}
        {!data.error && shown?.length === 0 && <p role="status">{tab !== "discover" || distance || visibility || matching || query || status
          ? "No parties match these filters." : "No open parties to discover."}</p>}
        <div className="sb-party-grid">
        {shown?.map((party) => {
          const live = party.status === "live";
          const exposure = Number((party as { stack?: { total_exposure?: number } }).stack?.total_exposure || 0);
          const accepted = Number((party as { stack?: { accepted_count?: number } }).stack?.accepted_count || 0);
          const host = (party as { host?: { display_name?: string } | null }).host?.display_name;
          const hostText = host ? (/^host\b/i.test(host.trim()) ? host.trim() : `Host ${host}`) : "";
          return <article className="sb-party-card" key={party.id} data-testid={`join-card-${party.id}`}>
            <div className="sb-party-card-art">
              <TargetIllustration name={party.target?.name || ""} />
              <p className={`sb-status-pill ${live ? "sb-status-live" : "sb-status-voting"}`}><i aria-hidden="true" />{data.error ? "Status unavailable" : live ? "Live" : "Voting"}</p>
            </div>
            <div className="sb-party-card-body">
              <h2>{partyTitle(party)}</h2>
              <p className="sb-party-card-meta">{party.target?.name || "Target pending"}{hostText ? ` · ${hostText}` : ""}</p>
              {formatStartsAt(sessionStartIso(party)) ? <p className="sb-party-card-meta" data-testid={`join-starts-${party.id}`}>{formatStartsAt(sessionStartIso(party))}</p> : null}
              <p className="sb-party-card-meta">
                {typeof party.member_count === "number" ? `${party.member_count} ${party.member_count === 1 ? "participant" : "participants"}` : "Participants unknown"}
                {` · ${party.rsvp_count ?? 0} RSVP${(party.rsvp_count ?? 0) === 1 ? "" : "s"}`}
                {` · ${visibilityLabels[party.visibility]}`}
                {party.distance_band_miles !== null ? ` · ${party.distance_band_miles > 500 ? "Over 500 mi" : `Within ${party.distance_band_miles} mi`}` : ""}
              </p>
              <p className={party.compatible === true ? "sb-party-card-meta sb-good" : "sb-party-card-meta"}>
                {framingLabel(party.compatible, currentPlainLanguage(party.my_role))}
              </p>
              <div className="sb-party-progress">
                <span>{exposure ? `${(exposure / 3600).toFixed(1)} hr` : "No integration yet"} · {accepted} accepted</span>
                <i style={{ ["--share" as string]: `${exposure ? Math.min(100, Math.round(exposure / 144)) : 0}%` }} />
              </div>
              <div className="sb-party-card-actions">
                <button className="sb-button sb-amber" disabled={busy} onClick={() => void open(party.id)}>
                  {party.is_member ? "Resume" : party.my_join_status === "pending" ? "Request pending" : party.join_approval ? "View" : "Join"}
                </button>
                <button className="sb-button sb-secondary" disabled={busy} onClick={() => void open(party.id)}>View</button>
                <button className="sb-button" disabled={busy} data-testid={`join-rsvp-${party.id}`} onClick={() => { void rsvpParty(party.id).then(() => data.refresh()).catch((err) => setError(message(err, "Could not RSVP."))); }}>
                  {party.my_rsvp ? "Cancel RSVP" : "RSVP"}
                </button>
              </div>
            </div>
          </article>;
        })}
        </div>
      </section>
    </div>
  </main>;
}
