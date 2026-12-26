import { Link, useRouter } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { HostReadinessCallout } from "./HostReadinessBanner";
import { classifyHostReadiness, type HostReadiness } from "./hostReadiness";
import { listJoinable, listMyParties, listOpenParties, type PartySummary } from "./parties";
import { partyTitle } from "./partyUtils";
import { assetRoot, targetArtwork } from "./starboardCatalog";
import { usePartyResource } from "./starboardParties";
import { formatStartsAt, sessionStartIso } from "./partySchedule";
import { rsvpParty } from "./parties";

function hours(seconds?: number | null) {
  const value = Number(seconds) || 0;
  if (value < 60) return "0 min";
  const h = value / 3600;
  return h >= 1 ? `${h.toFixed(1)} hr` : `${Math.round(value / 60)} min`;
}

function hostLine(name?: string | null) {
  const value = (name || "Unknown").trim();
  return /^host\b/i.test(value) ? value : `Host ${value}`;
}

function statusOf(party: PartySummary) {
  if (party.status === "live") return { key: "live", label: "Live" };
  if (party.status === "voting") return { key: "voting", label: "Voting" };
  return { key: "idle", label: "Idle" };
}

function PartyCard({ party, mine, onRsvp }: { party: PartySummary; mine: boolean; onRsvp: () => void }) {
  const title = partyTitle(party);
  const target = party.target?.name || "";
  const art = targetArtwork(target || title);
  const status = statusOf(party);
  const members = party.member_count ?? party.members?.length ?? 0;
  const rigs = party.members?.filter((row) => row.shooting).length ?? 0;
  const accepted = party.stack?.accepted_count ?? 0;
  const exposure = party.stack?.total_exposure ?? 0;
  const goal = Math.max(exposure, 1);
  const share = Math.min(100, Math.round((exposure / Math.max(goal, 4 * 3600)) * 100));
  const preview = party.stack?.preview_url || null;
  const starts = formatStartsAt(sessionStartIso(party));
  const rsvps = party.rsvp_count ?? 0;
  const action = mine || party.is_member ? "Resume" : party.status === "live" || party.status === "voting" ? "Join" : "View";
  const href = party.status === "voting"
    ? { pathname: "/party/vote" as const, params: { id: String(party.id) } }
    : mine || party.is_member
      ? { pathname: "/party/[id]" as const, params: { id: String(party.id) } }
      : { pathname: "/party/join" as const };

  return (
    <article className="sb-party-card" data-testid={`party-card-${party.id}`}>
      <div className="sb-party-card-art">
        {art ? <img src={assetRoot + (art.wide ?? art.thumbnail)} alt="" /> : preview ? <img src={preview} alt="" /> : <span>{(target || title).slice(0, 18)}</span>}
        <p className={`sb-status-pill sb-status-${status.key}`}>
          <i aria-hidden="true" />
          {status.label}
        </p>
      </div>
      <div className="sb-party-card-body">
        <h2>{title}</h2>
        <p className="sb-party-card-meta">{target || "Target pending"} · {hostLine(party.host?.display_name)}</p>
        {starts ? <p className="sb-party-card-meta" data-testid={`party-starts-${party.id}`}>{starts}</p> : null}
        <p className="sb-party-card-meta">{rigs} active {rigs === 1 ? "rig" : "rigs"} · {members} {members === 1 ? "participant" : "participants"} · {rsvps} RSVP{rsvps === 1 ? "" : "s"}</p>
        <div className="sb-party-progress" aria-label={`${hours(exposure)} integration`}>
          <span>{hours(exposure)} · {accepted} accepted</span>
          <i style={{ ["--share" as string]: `${Math.max(share, accepted ? 8 : 0)}%` }} />
        </div>
        <div className="sb-party-card-actions">
          <Link href={href as never} asChild>
            <a className="sb-button sb-amber">{action}</a>
          </Link>
          <Link href={{ pathname: "/party/[id]", params: { id: String(party.id) } }} asChild>
            <a className="sb-button sb-secondary">View</a>
          </Link>
          <button className="sb-button" type="button" data-testid={`party-rsvp-${party.id}`} onClick={onRsvp}>
            {party.my_rsvp ? "Cancel RSVP" : "RSVP"}
          </button>
        </div>
        {party.is_host ? <Link href={{ pathname: "/party/settings", params: { id: String(party.id) } }} asChild>
          <a className="sb-button sb-secondary" data-testid="party-switcher">Party settings</a>
        </Link> : null}
      </div>
    </article>
  );
}

export function StarboardParties() {
  const router = useRouter();
  const load = useCallback(async () => {
    const [mine, open, joinable] = await Promise.all([
      listMyParties().catch(() => [] as PartySummary[]),
      listOpenParties().catch(() => [] as PartySummary[]),
      listJoinable().catch(() => [] as PartySummary[]),
    ]);
    const mineIds = new Set(mine.map((party) => party.id));
    return {
      mine,
      open: open.filter((party) => !mineIds.has(party.id)),
      joinable,
    };
  }, []);
  const data = usePartyResource(load, 10000);
  const mine = data.data?.mine || [];
  const open = data.data?.open || [];
  const empty = !!data.data && !mine.length && !open.length;
  // #104 host GPU readiness, moved here because the desktop shell renders this list instead of /party/index.
  const [readiness, setReadiness] = useState<HostReadiness | null>(null);
  useEffect(() => {
    let cancelled = false;
    api("/api/host/stacking").then((body) => {
      if (!cancelled) setReadiness(body?.applicable ? classifyHostReadiness(body) : null);
    }).catch(() => { if (!cancelled) setReadiness(null); });
    return () => { cancelled = true; };
  }, []);

  return (
    <main className="sb-page sb-party-page sb-wave2" data-testid="starboard-parties">
      <header className="sb-wave2-head">
        <div>
          <h1>Star Parties</h1>
          <p>Resume a session you are in, or join an open party.</p>
        </div>
        <div className="sb-wave2-actions">
          <button className="sb-button sb-secondary" type="button" onClick={() => router.push("/party/host")}>I want to be a host</button>
          <button className="sb-button sb-amber" type="button" onClick={() => router.push("/party/create")}>Create a Party</button>
          <Link href="/party/join" asChild><a className="sb-button sb-secondary">Discover & Join</a></Link>
        </div>
      </header>
      <HostReadinessCallout readiness={readiness} />
      {data.error ? <p role="alert">{data.error}</p> : null}
      {!data.data && !data.error ? <p role="status">Loading parties…</p> : null}
      {mine.length ? <section>
        <h2>Your parties</h2>
        <div className="sb-party-grid">{mine.map((party) => <PartyCard key={party.id} party={party} mine onRsvp={() => { void rsvpParty(party.id).then(() => data.refresh()).catch(() => {}); }} />)}</div>
      </section> : null}
      {open.length ? <section>
        <h2>Open live parties</h2>
        <div className="sb-party-grid">{open.map((party) => <PartyCard key={party.id} party={party} mine={false} onRsvp={() => { void rsvpParty(party.id).then(() => data.refresh()).catch(() => {}); }} />)}</div>
      </section> : null}
      {empty ? <section className="sb-empty-card" data-testid="parties-empty">
        <h2>No active parties</h2>
        <p>Create one, or join an open session.</p>
      </section> : null}
    </main>
  );
}
