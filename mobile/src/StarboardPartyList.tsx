import { useRouter } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { AlbumPartyTile, BrowseSection, BrowseToolbar, FeaturedPartyHero } from "./AlbumPartyTile";
import { featuredBrowseParty, groupBrowseParties, hostLine, nebulaCoverUrl, tileActionLabel } from "./browseParties";
import { formatStartsAt, sessionStartIso } from "./partySchedule";
import { HostReadinessCallout } from "./HostReadinessBanner";
import { classifyHostReadiness, type HostReadiness } from "./hostReadiness";
import { listJoinable, listMyParties, listOpenParties, partyTitle, rsvpParty, type PartySummary } from "./parties";
import { usePartyResource } from "./starboardParties";

function PartyCard({ party, mine, onOpen, onRsvp, onSettings }: { party: PartySummary; mine: boolean; onOpen: () => void; onRsvp: () => void; onSettings: () => void }) {
  return (
    <AlbumPartyTile
      party={party}
      action={tileActionLabel(party, mine)}
      testID={`party-card-${party.id}`}
      onJoin={onOpen}
      onView={onOpen}
      onRsvp={onRsvp}
      extra={<>
        <p className="sb-album-meta">{hostLine(party.host?.display_name)}{formatStartsAt(sessionStartIso(party)) ? ` · ${formatStartsAt(sessionStartIso(party))}` : ""} · {party.my_rsvp ? "Cancel RSVP" : "RSVP"}</p>
        {party.is_host ? <button className="pill glass" type="button" data-testid="party-switcher" onClick={onSettings}>Party settings</button> : null}
      </>}
    />
  );
}

export function StarboardParties() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [shelf, setShelf] = useState<"all" | "live" | "tonight">("all");
  const load = useCallback(async () => {
    const [mine, open, joinable, past] = await Promise.all([
      listMyParties().catch(() => [] as PartySummary[]),
      listOpenParties().catch(() => [] as PartySummary[]),
      listJoinable().catch(() => [] as PartySummary[]),
      api("/api/parties?status=history").then((body) => (body.parties || []) as PartySummary[]).catch(() => [] as PartySummary[]),
    ]);
    const mineIds = new Set(mine.map((party) => party.id));
    return {
      mine,
      open: open.filter((party) => !mineIds.has(party.id)),
      joinable,
      past,
    };
  }, []);
  const data = usePartyResource(load, 10000);
  const mine = data.data?.mine || [];
  const open = data.data?.open || [];
  const past = data.data?.past || [];
  const match = (party: PartySummary) => `${partyTitle(party)} ${party.target?.name || ""}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase());
  const groupedOpen = groupBrowseParties(open.filter(match));
  const groupedMine = groupBrowseParties(mine.filter(match));
  const yoursLive = groupedMine.live;
  const scheduled = [...groupedMine.scheduled, ...groupedOpen.scheduled].filter((party, index, rows) => rows.findIndex((row) => row.id === party.id) === index);
  const pastShown = past.filter(match);
  const empty = !!data.data && !mine.length && !open.length && !past.length;
  const featured = featuredBrowseParty([...yoursLive, ...groupedOpen.live, ...scheduled, ...pastShown]);
  const nebula = nebulaCoverUrl([...mine, ...open, ...past]);
  const [readiness, setReadiness] = useState<HostReadiness | null>(null);
  useEffect(() => {
    let cancelled = false;
    api("/api/host/stacking").then((body) => {
      if (!cancelled) setReadiness(body?.applicable ? classifyHostReadiness(body) : null);
    }).catch(() => { if (!cancelled) setReadiness(null); });
    return () => { cancelled = true; };
  }, []);

  function openParty(party: PartySummary) {
    router.push(party.status === "voting"
      ? { pathname: "/party/vote", params: { id: String(party.id) } }
      : { pathname: "/party/[id]", params: { id: String(party.id) } });
  }

  return (
    <main className="sb-page sb-party-page sb-browse sb-wave2" data-testid="starboard-parties">
      <BrowseToolbar
        query={query}
        onQuery={setQuery}
        onCreate={() => router.push("/party/create")}
        createLabel="Create"
        filters={(
          <>
            <button type="button" aria-pressed={shelf === "all"} onClick={() => setShelf("all")}>All</button>
            <button type="button" aria-pressed={shelf === "live"} onClick={() => setShelf("live")}>Live</button>
            <button type="button" aria-pressed={shelf === "tonight"} onClick={() => setShelf("tonight")}>Tonight</button>
          </>
        )}
        extra={<>
          <button className="pill glass" type="button" onClick={() => router.push("/party/host")}>I want to be a host</button>
          <button className="pill glass" type="button" onClick={() => router.push("/party/join")}>Discover</button>
        </>}
      />
      <FeaturedPartyHero
        party={featured}
        fallbackTitle="Available Star Parties"
        fallbackSubtitle="Resume a session you are in, or join an open party."
        cover={nebula}
        joinLabel={featured ? tileActionLabel(featured, !!featured.is_member || !!featured.is_host) : "Join"}
        onJoin={() => featured && openParty(featured)}
        onSecondary={() => featured && openParty(featured)}
      />
      <HostReadinessCallout readiness={readiness} />
      {data.error ? <p role="alert">{data.error}</p> : null}
      {!data.data && !data.error ? <p role="status">Loading parties…</p> : null}
      {shelf !== "tonight" && yoursLive.filter((party) => party.id !== featured?.id).length ? <BrowseSection title="Your parties" count={yoursLive.filter((party) => party.id !== featured?.id).length} testID="browse-yours">
        <div className="sb-album-grid sb-party-grid">{yoursLive.filter((party) => party.id !== featured?.id).map((party) => <PartyCard key={party.id} party={party} mine onOpen={() => openParty(party)} onSettings={() => router.push({ pathname: "/party/settings", params: { id: String(party.id) } })} onRsvp={() => { void rsvpParty(party.id).then(() => data.refresh()).catch(() => {}); }} />)}</div>
      </BrowseSection> : null}
      {shelf !== "tonight" && groupedOpen.live.filter((party) => party.id !== featured?.id).length ? <BrowseSection title="Live Now" count={groupedOpen.live.filter((party) => party.id !== featured?.id).length} testID="browse-live">
        <div className="sb-album-grid sb-party-grid">{groupedOpen.live.filter((party) => party.id !== featured?.id).map((party) => <PartyCard key={party.id} party={party} mine={false} onOpen={() => router.push("/party/join")} onSettings={() => router.push({ pathname: "/party/settings", params: { id: String(party.id) } })} onRsvp={() => { void rsvpParty(party.id).then(() => data.refresh()).catch(() => {}); }} />)}</div>
      </BrowseSection> : null}
      {shelf !== "live" && scheduled.length ? <BrowseSection title="Starting Tonight" count={scheduled.length} testID="browse-scheduled">
        <div className="sb-album-grid sb-party-grid">
          {scheduled.map((party) => (
            <PartyCard key={party.id} party={party} mine={!!party.is_member || !!party.is_host} onOpen={() => openParty(party)} onSettings={() => router.push({ pathname: "/party/settings", params: { id: String(party.id) } })} onRsvp={() => { void rsvpParty(party.id).then(() => data.refresh()).catch(() => {}); }} />
          ))}
        </div>
      </BrowseSection> : null}
      {shelf === "all" && pastShown.length ? <BrowseSection title="Past Parties" count={pastShown.length} testID="browse-past">
        <div className="sb-album-grid sb-party-grid">{pastShown.map((party) => <PartyCard key={party.id} party={party} mine={!!party.is_member} onOpen={() => openParty(party)} onSettings={() => router.push({ pathname: "/party/settings", params: { id: String(party.id) } })} onRsvp={() => { void rsvpParty(party.id).then(() => data.refresh()).catch(() => {}); }} />)}</div>
      </BrowseSection> : null}
      {empty ? <section className="sb-empty-card" data-testid="parties-empty">
        <h2>No active parties</h2>
        <p>Create one, or join an open session.</p>
      </section> : null}
    </main>
  );
}
