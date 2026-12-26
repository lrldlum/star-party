import { useState, type ReactNode } from "react";
import { partyTitle } from "./parties";
import {
  browseCoverUrl,
  browseMetaLine,
  browseBucket,
  onlineRigCount,
  shelfTimeLabel,
  targetHostLine,
  type BrowseParty,
} from "./browseParties";
import { formatStartsAt, sessionStartIso } from "./partySchedule";

type TileParty = BrowseParty & {
  is_member?: boolean;
  is_host?: boolean;
  my_rsvp?: boolean;
  my_join_status?: string | null;
  join_approval?: boolean;
};

export function BrowseToolbar({
  query,
  onQuery,
  filters,
  createLabel = "Create",
  onCreate,
  extra,
}: {
  query: string;
  onQuery: (value: string) => void;
  filters: ReactNode;
  createLabel?: string;
  onCreate: () => void;
  extra?: ReactNode;
}) {
  return (
    <div className="sb-browse-toolbar" data-testid="browse-toolbar">
      <label className="sb-browse-search">
        <span className="sb-visually-hidden">Party or target</span>
        <input type="search" value={query} onChange={(event) => onQuery(event.target.value)} placeholder="Search parties" />
      </label>
      <div className="sb-browse-seg" role="group" aria-label="Discovery view">{filters}</div>
      {extra}
      <button className="pill pri sb-browse-create" type="button" onClick={onCreate}>{createLabel}</button>
    </div>
  );
}

export function FeaturedPartyHero({
  party,
  fallbackTitle,
  fallbackSubtitle,
  cover,
  joinLabel,
  onJoin,
  onSecondary,
  secondaryLabel = "View",
}: {
  party?: TileParty | null;
  fallbackTitle: string;
  fallbackSubtitle: string;
  cover: string;
  joinLabel?: string;
  onJoin?: () => void;
  onSecondary?: () => void;
  secondaryLabel?: string;
}) {
  const live = party ? browseBucket(party) === "live" && (party.status === "live" || party.status === "open") : false;
  const title = party ? partyTitle(party as never) : fallbackTitle;
  const subtitle = party ? targetHostLine(party) : fallbackSubtitle;
  const meta = party ? browseMetaLine(party) : "";
  return (
    <header className="sb-browse-hero" data-testid="browse-hero">
      <div className="sb-browse-nebula" aria-hidden="true">
        <img src={party ? browseCoverUrl(party) : cover} alt="" />
        <span className="sb-browse-fade" />
        <span className="sb-browse-tint" />
      </div>
      <div className="sb-featured">
        <img className="sb-featured-art" src={party ? browseCoverUrl(party) : cover} alt="" />
        <div className="sb-featured-copy">
          {party ? (
            <p className={`sb-featured-eyebrow${live ? " is-live" : ""}`}>
              {live ? <i aria-hidden="true" /> : null}
              {live ? "LIVE NOW" : browseBucket(party) === "scheduled" ? "STARTING TONIGHT" : "STAR PARTY"}
            </p>
          ) : <p className="sb-featured-eyebrow">AVAILABLE STAR PARTIES</p>}
          <h1>{title}</h1>
          <p className="sb-featured-sub">{subtitle}</p>
          {meta ? <p className="sb-featured-meta">{meta}</p> : null}
          {party ? (
            <div className="sb-featured-actions">
              <button className="pill pri" type="button" onClick={onJoin}>{joinLabel || "Join"}</button>
              <button className="pill glass" type="button" onClick={onSecondary}>{secondaryLabel}</button>
            </div>
          ) : null}
        </div>
      </div>
    </header>
  );
}

export function BrowseSection({
  title,
  count,
  children,
  testID,
}: {
  title: string;
  count?: number;
  children: ReactNode;
  testID?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <section className={`sb-browse-section${open ? " is-open" : ""}`} data-testid={testID}>
      <div className="sb-shelf-head">
        <h2>{title}</h2>
        {typeof count === "number" ? <span className="sb-shelf-count">{count}</span> : null}
        {typeof count === "number" && count > 5 ? (
          <button className="sb-see-all" type="button" onClick={() => setOpen((value) => !value)}>{open ? "Show Less" : "See All"}</button>
        ) : <span className="sb-see-all">See All</span>}
      </div>
      {children}
    </section>
  );
}

export function AlbumPartyTile({
  party,
  action,
  onJoin,
  onView,
  onRsvp,
  testID,
  extra,
}: {
  party: TileParty;
  action: string;
  onJoin?: () => void;
  onView?: () => void;
  onRsvp?: () => void;
  joinHref?: ReactNode;
  viewHref?: ReactNode;
  testID: string;
  extra?: ReactNode;
}) {
  const title = partyTitle(party as never);
  const live = (party.status === "live" || party.status === "open") && browseBucket(party) === "live";
  const scheduled = browseBucket(party) === "scheduled";
  const rigs = onlineRigCount(party);
  const starts = formatStartsAt(sessionStartIso(party));
  const time = shelfTimeLabel(party);
  const reserve = action === "Reserve" || (scheduled && action !== "Resume");
  const rsvpId = testID.replace("join-card-", "join-rsvp-").replace("party-card-", "party-rsvp-");

  return (
    <article className="sb-party-card sb-album-tile" data-testid={testID}>
      <button className="sb-album-hit" type="button" onClick={onView || onJoin} aria-label={`${title}, ${targetHostLine(party)}`}>
        <span className="sb-album-art sb-party-card-art">
          <img src={browseCoverUrl(party)} alt="" />
          <span className={`bpill sb-bpill-tl${live ? " is-live" : ""}`} data-testid={live ? `${testID}-live` : undefined}>
            {live ? <i aria-hidden="true" /> : null}
            {live ? "LIVE" : time || (party.status === "voting" ? "Voting" : party.status === "closed" ? "Ended" : "Open")}
          </span>
          <span className="bpill sb-bpill-bl">{live ? `${rigs} ${rigs === 1 ? "rig" : "rigs"}` : scheduled ? "Club night" : `${party.member_count ?? party.members?.length ?? 0} in`}</span>
        </span>
        <span className="sb-album-title">{title}</span>
        <span className="sb-album-sub sb-party-card-meta">{targetHostLine(party)}</span>
      </button>
      {starts ? <p className="sb-album-meta" data-testid={`${testID}-starts`}>{starts}</p> : null}
      <div className="sb-album-foot sb-album-actions sb-party-card-actions">
        <span className="sb-album-meta">{browseMetaLine(party)}</span>
        <button
          className={reserve ? "join" : "join acc"}
          type="button"
          data-testid={reserve ? rsvpId : `${testID}-join`}
          onClick={reserve && onRsvp ? onRsvp : onJoin}
        >
          {reserve && party.my_rsvp ? "Reserved" : action}
        </button>
      </div>
      {extra}
    </article>
  );
}
