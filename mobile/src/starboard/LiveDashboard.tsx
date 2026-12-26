// Windows live dashboard, laid out like the concept crop. Values come from telemetry.
import type { FormEvent, ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import { Link } from "expo-router";
import type { DashboardView } from "../dashboardModel";
import { formatChatTime, goalLabel, sessionDataLabel } from "../dashboardModel";
import { dashboardLayout } from "../dashboardLayout";
import { scrollChatList, visibleChatBody } from "../chatDisplay";
import { lastRejectLine } from "../rejectReasons";
import { filterDisplayName, formatExposureHours, uiLabel } from "../plainLanguage";
import { LIVE_STACK_EXPLAINER } from "../targetBlurb";
import { scoreForMember, sessionScoreLine, type SessionScore } from "../lifetime";
import { LiveImagePinsOverlay } from "../LiveImagePinsOverlay";
import { LiveCompareLayer } from "../LiveCompareLayer";
import { CrossfadeStackPicture } from "../CrossfadeStackImage";

type ChatMessage = { id: number; body: string; display_name?: string; created_at?: string; deleted?: boolean };

const FILTER_TONE: Record<string, string> = {
  L: "l", R: "r", G: "g", B: "b", Ha: "ha", OIII: "oiii", SII: "sii", OSC: "osc",
};

function hoursText(hours: number, plain = false): string {
  return formatExposureHours(hours, plain);
}

function plainExposure(line: string): string {
  return line.replace(/^OSC(?: \/ no filter)?\b/, "Color camera");
}

function Icon({ d }: { d: string }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24"><path d={d} /></svg>;
}

const I = {
  fit: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
  plus: "M12 5v14M5 12h14",
  minus: "M5 12h14",
  full: "M8 3H3v5M16 3h5v5M8 21H3v-5M16 21h5v-5",
  layers: "M12 3 3 8l9 5 9-5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5",
  camera: "M4 8h3l2-2h6l2 2h3v11H4zM12 10a4 4 0 1 0 0 8 4 4 0 0 0 0-8z",
  reject: "M6 6l12 12M18 6 6 18",
  users: "M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0z",
  disk: "M4 6h16v12H4zM4 10h16M8 14h4",
  scope: "M4 14 16 8l3 3-12 6zM14 16v3M10 18l-3 3M18 18l3 3",
  play: "M8 5v14l11-7z",
  image: "M4 5h16v14H4zM4 15l4-4 3 3 3-3 6 6",
  bars: "M5 19V9M12 19V5M19 19v-7",
  target: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z",
  gear: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM4 12h2M18 12h2M12 4v2M12 18v2M6.3 6.3l1.4 1.4M16.3 16.3l1.4 1.4M17.7 6.3l-1.4 1.4M7.7 16.3l-1.4 1.4",
  more: "M6 12h.01M12 12h.01M18 12h.01",
  send: "M4 12 20 4l-6 16-2-6z",
  close: "M6 6l12 12M18 6 6 18",
  cloud: "M7 18h10a4 4 0 0 0 0-8 5 5 0 0 0-9.6-1.5A3.5 3.5 0 0 0 7 18z",
};

export function LiveDashboard({
  view, loading, error, imageUrl, live, closed, width, processed, stack,
  chatOpen, setChatOpen, chat, draft, setDraft, send, onChatFocus,
  liveTime, participants, showStart, onStart, onLive, onTimeline, onReopen,
  gear, more, stackHint, calibration, darkSkyUrl, emptyState,
  failoverBanner, canManageCohost, onPromote, onDemote,
  plainLanguage = false, showPlainToggle = false, onTogglePlainLanguage,
  targetBlurb, liveExplainer = LIVE_STACK_EXPLAINER, scores, onTheater,
  partyId, pinRole, canModeratePins, onWalkupQr,
}: {
  view: DashboardView;
  loading: boolean;
  error: string;
  imageUrl: string | null;
  stack?: Record<string, unknown> | null;
  live: boolean;
  closed?: boolean;
  width: number;
  processed: boolean;
  chatOpen: boolean;
  setChatOpen: (open: boolean) => void;
  chat: ChatMessage[];
  draft: string;
  setDraft: (value: string) => void;
  send: (event: FormEvent) => void;
  onChatFocus?: () => void;
  liveTime: string;
  participants: number;
  showStart: boolean;
  onStart: () => void;
  onLive: () => void;
  onTimeline: () => void;
  onReopen?: () => void;
  gear: ReactNode;
  more: ReactNode;
  stackHint?: string;
  calibration?: ReactNode;
  failoverBanner?: string | null;
  canManageCohost?: boolean;
  onPromote?: (memberId: string) => void;
  onDemote?: (memberId: string) => void;
  darkSkyUrl?: string | null;
  emptyState?: ReactNode;
  plainLanguage?: boolean;
  showPlainToggle?: boolean;
  onTogglePlainLanguage?: (on: boolean) => void;
  targetBlurb?: string | null;
  liveExplainer?: string;
  scores?: SessionScore[] | null;
  onTheater?: () => void;
  partyId?: string;
  pinRole?: string | null;
  canModeratePins?: boolean;
  onWalkupQr?: () => void;
}) {
  const layout = dashboardLayout(width, chatOpen);
  const dockChat = layout.chat === "dock";
  const [mode, setMode] = useState<"fill" | "fit" | "native" | "zoom">("fit");
  const [zoom, setZoom] = useState(1);
  const [inspOpen, setInspOpen] = useState(true);
  const [inspSeg, setInspSeg] = useState<"cal" | "rigs" | "chat">("rigs");
  const narrow = width < 800;
  const [masterKind, setMasterKind] = useState<"standard" | "dark-sky">("standard");
  const shownUrl = masterKind === "dark-sky" && darkSkyUrl ? darkSkyUrl : imageUrl;
  const maxHours = Math.max(0.01, ...view.rigs.map((rig) => Number(rig.hoursAcc) || 0));
  const sessionData = sessionDataLabel(view.storage.usedGb, view.storage.line, live);
  const rejectedPct = view.accepted + view.rejected > 0 ? Math.round(view.rejected / (view.accepted + view.rejected) * 1000) / 10 : 0;
  const myScore = scores?.find((row) => row.is_you) || null;

  return (
    <div className="sb-concept og-live" data-testid="live-dashboard" data-layout={layout.stacked ? "stack" : "columns"} data-chat={layout.chat} data-template="observatory-glass" data-narrow={narrow ? "1" : "0"} data-insp={inspOpen ? "open" : "closed"} data-seg={inspSeg}>
      <section className="sb-concept-image" data-testid="dash-zone-image">
        <div className={`sb-concept-viewport sb-concept-viewport-${mode}`} data-testid="live-stage" style={{ position: "relative" }}>
          {error && !shownUrl ? <p role="alert">{error}</p> : shownUrl ? (
            <CrossfadeStackPicture src={shownUrl} alt={masterKind === "dark-sky" ? "Dark-sky weighted master" : "Live stack"} testID="live-image" imgStyle={mode === "zoom" ? { transform: `scale(${zoom})` } : undefined} />
          ) : emptyState ? (
            <div className="sb-empty-prompt">{emptyState}</div>
          ) : <p>Waiting for the first preview.</p>}
          {partyId && shownUrl ? (
            <LiveImagePinsOverlay
              partyId={partyId}
              role={pinRole}
              closed={!!closed}
              view={{ scale: mode === "zoom" ? zoom : 1, x: 0, y: 0 }}
              canModerate={!!canModeratePins}
            />
          ) : null}
        </div>
        {shownUrl && emptyState ? <div className="sb-empty-float">{emptyState}</div> : null}
        <LiveCompareLayer stack={stack as any} server="" width={Math.max(280, width - (layout.chat === "dock" ? layout.chatWidth : 0) - 48)} height={Math.max(180, Math.round(width * 0.38))} />
        {darkSkyUrl && !narrow ? (
          <div className="sb-master-variant-toggle" data-testid="master-variant-toggle">
            <button type="button" aria-pressed={masterKind === "standard"} data-testid="master-standard" onClick={() => setMasterKind("standard")}>Standard</button>
            <button type="button" aria-pressed={masterKind === "dark-sky"} data-testid="master-dark-sky" onClick={() => setMasterKind("dark-sky")}>Dark-sky weighted</button>
          </div>
        ) : null}
      </section>

      <header className="hud sb-concept-head">
        <div className="hud-pill sb-concept-title">
          {live ? <><i className="hud-dot" aria-hidden="true" /><span className="sb-concept-live" data-testid="live-badge">LIVE</span></> : closed ? (
            <button type="button" className="sb-concept-closed" data-testid="closed-reopen" onClick={onReopen}>Closed · Reopen</button>
          ) : null}
          <h2 data-testid="dash-target">{loading ? "Loading the live session." : view.title}</h2>
          <span className="hud-meta">{loading ? "…" : `${view.accepted} ${view.accepted === 1 ? "sub" : "subs"}`}</span>
          <span className="hud-meta">{loading ? "…" : hoursText(view.integrationHours, plainLanguage)}</span>
          <span className="hud-meta">{loading ? "…" : liveTime}</span>
        </div>
        {onWalkupQr ? <button type="button" className="sb-button" data-testid="walkup-qr-open" onClick={onWalkupQr}>Walk-up QR</button> : null}
        <p hidden>{loading ? "Loading session stats." : `${plainLanguage ? uiLabel("collaborativeSession", true) : "Collaborative Session"} · ${view.activeCount} Active ${view.activeCount === 1 ? "Rig" : "Rigs"} · ${participants} ${participants === 1 ? "Participant" : "Participants"}`}</p>
        {targetBlurb ? (
          <div className="sb-spectator-guide" data-testid="spectator-guide">
            {showPlainToggle ? (
              <button type="button" className="sb-button" data-testid="plain-language-toggle" aria-pressed={plainLanguage} onClick={() => onTogglePlainLanguage?.(!plainLanguage)}>
                {plainLanguage ? "Plain language: on" : "Plain language: off"}
              </button>
            ) : null}
            <p data-testid="target-blurb">{targetBlurb}</p>
            <p data-testid="live-stack-explainer">{liveExplainer}</p>
          </div>
        ) : showPlainToggle ? (
          <button type="button" className="sb-button" data-testid="plain-language-toggle" aria-pressed={plainLanguage} onClick={() => onTogglePlainLanguage?.(!plainLanguage)}>
            {plainLanguage ? "Plain language: on" : "Plain language: off"}
          </button>
        ) : null}
        <article className="sb-concept-statbox"><strong>{loading ? "…" : liveTime}</strong><span>{uiLabel("liveTime", plainLanguage)}</span></article>
        <article className="sb-concept-statbox"><strong>{loading ? "…" : hoursText(view.integrationHours, plainLanguage)}</strong><span>{uiLabel("totalIntegration", plainLanguage)}</span></article>
        <button type="button" className="ib" aria-label={inspOpen ? "Hide inspector" : "Show inspector"} aria-pressed={inspOpen} onClick={() => setInspOpen(!inspOpen)} data-testid="insp-toggle">☰</button>
        <button type="button" className="ib" aria-label="Chat" aria-expanded={chatOpen} onClick={() => setChatOpen(!chatOpen)}>💬</button>
        <details className="sb-concept-pop">
          <summary className="ib" aria-label="More" data-testid="live-more"><Icon d={I.more} /></summary>
          <div data-testid="live-more-menu">
            <p className="sb-session-score" data-testid="session-score">{myScore ? `You · ${sessionScoreLine(myScore)}` : "Tonight · no rated frames yet"}</p>
            {more}
          </div>
        </details>
      </header>

      <div className="micro">
        <div className="sb-concept-zoom">
          <button type="button" className="pill" aria-label="Fit" aria-pressed={mode === "fit"} onClick={() => { setMode("fit"); setZoom(1); }}><Icon d={I.fit} /></button>
          <button type="button" className="pill" aria-pressed={mode === "native"} onClick={() => { setMode("native"); setZoom(1); }}>1:1</button>
          <button type="button" className="pill" aria-label="Zoom in" onClick={() => { setMode("zoom"); setZoom((value) => Math.min(8, value * 1.25)); }}><Icon d={I.plus} /></button>
          <button type="button" className="pill" aria-label="Zoom out" onClick={() => { setMode("zoom"); setZoom((value) => Math.max(1, value / 1.25)); }}><Icon d={I.minus} /></button>
          <button type="button" className="pill" aria-label="Fullscreen" onClick={() => {
            const node = document.querySelector("[data-testid=live-stage]");
            if (node && document.fullscreenElement) void document.exitFullscreen();
            else if (node) void (node as HTMLElement).requestFullscreen();
          }}><Icon d={I.full} /></button>
          {onTheater ? <button type="button" className="pill sb-theater-trigger" aria-label="Enter Theater Mode" data-testid="live-open-theater" onClick={onTheater}>Theater</button> : null}
        </div>
        <span className="sb-concept-feed" title={stackHint || undefined}>{uiLabel("liveStack", plainLanguage)} ({processed ? "Processed" : "Raw"})</span>
        <div className="og-look">{gear}</div>
      </div>

      <aside className="insp" data-testid="live-inspector" data-collapsed={inspOpen ? "0" : "1"} data-sheet={narrow ? "1" : "0"} data-seg={inspSeg}>
        <div className="insp-grab" aria-hidden="true" />
        {darkSkyUrl && narrow ? (
          <div className="sb-master-seg" data-testid="master-variant-toggle" role="group" aria-label="Master variant">
            <button type="button" aria-pressed={masterKind === "standard"} data-testid="master-standard" onClick={() => setMasterKind("standard")}>Standard</button>
            <button type="button" aria-pressed={masterKind === "dark-sky"} data-testid="master-dark-sky" onClick={() => setMasterKind("dark-sky")}>Dark-sky weighted</button>
          </div>
        ) : null}
        <div className="seg" role="tablist" aria-label="Inspector">
          <button type="button" role="tab" aria-selected={inspSeg === "rigs"} onClick={() => setInspSeg("rigs")}>Rigs</button>
          <button type="button" role="tab" aria-selected={inspSeg === "cal"} onClick={() => setInspSeg("cal")}>Calibration</button>
          <button type="button" role="tab" aria-selected={inspSeg === "chat"} onClick={() => { setInspSeg("chat"); setChatOpen(true); }}>Chat</button>
        </div>
        <div className="insp-pane insp-pane-cal">
        <div className="insp-section" data-testid="insp-calibration">
          {calibration ? <details className="sb-party-cal-fold" data-testid="party-calibration-fold" open={inspSeg === "cal" || !narrow}><summary>Party calibration</summary>{calibration}</details> : <p>Calibration stays with the party host.</p>}
        </div>
        <section className="sb-concept-filters insp-section" data-testid="dash-zone-filters">
          <h3>{uiLabel("integrationByFilter", plainLanguage)}</h3>
          {loading ? <p>Loading session stats.</p> : view.filters.length ? view.filters.map((row) => (
            <div className={`sb-concept-filter sb-tone-${FILTER_TONE[row.name] || "other"}`} key={row.name}>
              <b title={goalLabel(row.name).title}>{plainLanguage ? filterDisplayName(row.name, true) : goalLabel(row.name).text}</b>
              <span>{row.goalHours ? `${hoursText(row.hoursNumber, plainLanguage)} / ${hoursText(row.goalHours, plainLanguage)}` : hoursText(row.hoursNumber, plainLanguage)}</span>
              <em>{row.goalHours && row.percent != null ? `${Math.round(row.percent * 100)}%` : ""}</em>
              <i style={{ ["--share" as string]: `${Math.max(4, Math.round(row.share * 100))}%` }} />
            </div>
          )) : <p>No filter totals yet.</p>}
        </section>
        <section className="sb-concept-session insp-section" data-testid="dash-zone-stats">
          <h3>{uiLabel("sessionStats", plainLanguage)}</h3>
          <Stat icon={I.layers} value={loading ? "…" : hoursText(view.integrationHours, plainLanguage)} label={uiLabel("integration", plainLanguage)} />
          <Stat icon={I.camera} value={loading ? "…" : String(view.accepted)} label={uiLabel("acceptedFrames", plainLanguage)} />
          <Stat icon={I.reject} value={loading ? "…" : `${view.rejected} (${rejectedPct}%)`} label={uiLabel("rejected", plainLanguage)} detail={loading ? null : (view.lastRejectReason || lastRejectLine(view.rejections))} />
          <Stat icon={I.users} value={loading ? "…" : `${view.activeCount} / ${view.rigCount}`} label={uiLabel(view.rigCount === 1 ? "activeRig" : "activeRigs", plainLanguage)} />
          <Stat icon={I.disk} value={loading ? "…" : sessionData} label={uiLabel("sessionData", plainLanguage)} storage />
        </section>
        </div>
        <section className="sb-concept-contrib insp-section insp-pane insp-pane-rigs" data-testid="dash-zone-rigs">
          {failoverBanner ? <p className="sb-failover-banner" data-testid="failover-banner" role="status">{failoverBanner}</p> : null}
          <h3>{uiLabel("contributors", plainLanguage)} ({loading ? "…" : view.activeCount} Active)</h3>
          {loading ? <p>Loading contributors.</p> : view.empty ? <p>Waiting for the first sub.</p> : narrow ? (
            <div className="og-rig-list">
              {view.rigs.map((rig) => (
                <div className="og-rig-line" key={rig.id || rig.name} data-testid={`rig-${rig.name}`}>
                  <div className="og-rig-copy">
                    <strong>{rig.name}</strong>
                    <span>{[rig.host ? "Host" : rig.cohost ? "Co-Host" : null, plainLanguage ? plainExposure(rig.exposureLine) : rig.exposureLine, labelFor(rig.status)].filter(Boolean).join(" · ")}</span>
                  </div>
                  <div className="og-rig-meta">
                    <i className={`og-dot og-dot-${rig.status === "uploading" ? "uploading" : rig.health === "slow" || rig.status === "idle" || rig.status === "clouds" ? "idle" : "imaging"}`} />
                    <span>{rig.accepted} {rig.accepted === 1 ? "sub" : "subs"} / {plainLanguage ? hoursText(Number(rig.hoursAcc) || 0, true) : rig.integrationText}</span>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <table>
              <thead><tr><th>{uiLabel("rigLocation", plainLanguage)}</th><th>Sky</th><th>Status</th><th>{uiLabel("currentExposure", plainLanguage)}</th><th>{uiLabel("integration", plainLanguage)}</th><th>Stack weight</th></tr></thead>
              <tbody>
                {view.rigs.map((rig) => (
                  <ContributorRows key={rig.id || rig.name} rig={rig} maxHours={maxHours} plainLanguage={plainLanguage} score={scoreForMember(scores, rig.memberId)} canManageCohost={canManageCohost} onPromote={onPromote} onDemote={onDemote} />
                ))}
              </tbody>
            </table>
          )}
        </section>
        <div className="insp-pane insp-pane-chat">
        {dockChat || chatOpen || narrow ? <ChatPanel messages={chat} draft={draft} setDraft={setDraft} send={send} onFocus={onChatFocus} onClose={() => setChatOpen(false)} /> : null}
        </div>
      </aside>
      {layout.chat === "drawer" && !narrow ? (
        <div className="sb-concept-drawer" data-testid="dash-chat-drawer">
          <ChatPanel messages={chat} draft={draft} setDraft={setDraft} send={send} onFocus={onChatFocus} onClose={() => setChatOpen(false)} />
        </div>
      ) : null}

      <footer className="sb-concept-bar">
        {showStart ? <button type="button" className="sb-concept-start" data-testid="start-imaging" onClick={onStart}><Icon d={I.play} />Start Imaging</button> : null}
        <button type="button" data-testid="live-tab-dashboard" onClick={onLive}><Icon d={I.image} />Live View</button>
        <button type="button" data-testid="live-tab-timeline" onClick={onTimeline}><Icon d={I.bars} />Timeline</button>
        <Link href="/party/vote" className="sb-concept-link"><Icon d={I.target} />Vote / Target</Link>
        <details className="sb-concept-pop">
          <summary aria-label="Settings"><Icon d={I.gear} /></summary>
          <div>Look sliders sit in the bottom dock.</div>
        </details>
      </footer>
    </div>
  );
}

function ContributorRows({ rig, maxHours, plainLanguage = false, score, canManageCohost, onPromote, onDemote }: { rig: DashboardView["rigs"][number]; maxHours: number; plainLanguage?: boolean; score?: SessionScore | null; canManageCohost?: boolean; onPromote?: (memberId: string) => void; onDemote?: (memberId: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <tr data-testid={`rig-${rig.name}`}>
        <td><span className="sb-rig-thumb">{rig.photo ? <img src={rig.photo} alt="" /> : <Icon d={I.scope} />}</span><span className="sb-contrib-who"><strong>{rig.name}</strong>{rig.host ? <small>Host</small> : rig.cohost ? <small data-testid={`cohost-badge-${rig.memberId || rig.name}`}>Co-Host</small> : null}{rig.departed ? <small data-testid={`departed-${rig.memberId || rig.name}`}>Left the party</small> : null}{canManageCohost && !rig.host && !rig.departed && rig.memberId ? (rig.cohost ? <button type="button" className="sb-cohost-action" data-testid={`demote-${rig.memberId}`} onClick={() => onDemote?.(rig.memberId)}>Remove co-host</button> : <button type="button" className="sb-cohost-action" data-testid={`promote-${rig.memberId}`} onClick={() => onPromote?.(rig.memberId)}>Make co-host</button>) : null}{score ? <small data-testid={`rig-score-${rig.name}`}>{sessionScoreLine(score)}</small> : null}<span className="sb-contrib-health"><span data-testid={`frames-${rig.name}`}>{rig.framesText}</span><span aria-hidden="true">·</span><span data-testid={`hfr-${rig.name}`}>HFR {rig.hfrText}</span><span aria-hidden="true">·</span><span data-testid={`last-frame-${rig.name}`}>{rig.lastFrameText}</span><span className={`sb-health-badge sb-health-${rig.health}`} data-testid={`health-${rig.health}`}>{rig.healthLabel}</span></span></span></td>
        <td data-testid={`sky-${rig.name}`}>{rig.bortle != null ? `B${rig.bortle}` : "—"}{rig.skyLabel ? ` · ${rig.skyLabel}` : ""}</td>
        <td><span className={`sb-concept-status sb-status-${rig.status}`} data-testid={`status-${rig.status}`}>{rig.status === "uploading" ? <Icon d={I.cloud} /> : <i />}{labelFor(rig.status)}</span></td>
        <td>{plainLanguage ? plainExposure(rig.exposureLine) : rig.exposureLine}{rig.progress != null ? ` (${rig.progress}%)` : ""}</td>
        <td><span className="sb-concept-hours"><i style={{ ["--share" as string]: `${Math.max(6, Math.round((Number(rig.hoursAcc) || 0) / maxHours * 100))}%` }} /><span>{plainLanguage ? hoursText(Number(rig.hoursAcc) || 0, true) : rig.integrationText}</span></span></td>
        <td>
          <button type="button" className="sb-stack-weight" data-testid={`stack-weight-${rig.name}`} title={rig.stackWeightDetail} aria-expanded={open} onClick={() => setOpen(!open)}>
            {rig.stackWeightText}
          </button>
        </td>
      </tr>
      {open ? (
        <tr className="sb-stack-weight-detail" data-testid={`stack-weight-detail-${rig.name}`}>
          <td colSpan={6}>
            <p>{rig.stackWeightDetail}</p>
            {rig.subs.length ? (
              <ul>
                {rig.subs.map((sub) => (
                  <li key={sub.id} data-testid={`stack-weight-sub-${sub.id}`}>
                    <span>{sub.label}</span>
                    <button type="button" className="sb-stack-weight" title={sub.stackWeightDetail}>{sub.stackWeightText}</button>
                  </li>
                ))}
              </ul>
            ) : null}
          </td>
        </tr>
      ) : null}
    </>
  );
}

function labelFor(status: string): string {
  if (status === "imaging") return "Imaging";
  if (status === "uploading") return "Uploading";
  if (status === "clouds") return "Clouds";
  if (status === "idle") return "Idle";
  return "Offline";
}

function Stat({ icon, value, label, storage, detail }: { icon: string; value: string; label: string; storage?: boolean; detail?: string | null }) {
  return (
    <p className={storage ? "sb-concept-stat-row sb-concept-stat-storage" : "sb-concept-stat-row"} data-testid={`session-stat-${label.toLowerCase().replace(/\s+/g, "-")}`}>
      <span className="sb-concept-stat-label"><Icon d={icon} /><em>{label}</em></span>
      <strong title={value}>{value}</strong>
      {detail ? <small className="sb-reject-reason" data-testid="last-reject-reason">{detail}</small> : null}
    </p>
  );
}

function ChatPanel({ messages, draft, setDraft, send, onFocus, onClose }: {
  messages: ChatMessage[];
  draft: string;
  setDraft: (value: string) => void;
  send: (event: FormEvent) => void;
  onFocus?: () => void;
  onClose: () => void;
}) {
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    const node = list.current;
    const last = node?.lastElementChild as HTMLElement | null;
    scrollChatList(node, last);
  }, [messages]);
  return (
    <aside className="sb-concept-chat" data-testid="live-chat">
      <header>
        <span>Chat <i /> Live</span>
        <button type="button" aria-label="Close chat" data-testid="live-chat-toggle" aria-expanded="true" onClick={onClose}><Icon d={I.close} /></button>
      </header>
      <ul ref={list}>
        {messages.map((message) => {
          const name = message.display_name || "Member";
          const stamp = formatChatTime(message.created_at);
          const body = message.deleted ? "Removed" : visibleChatBody(message.body);
          return <li key={message.id}><b aria-hidden="true">{name.slice(0, 1).toUpperCase()}</b><div><strong>{name}</strong> {stamp ? <time>{stamp}</time> : null}<p data-testid={body.startsWith("Framing lock") ? "framing-lock-chat" : undefined}>{body}</p></div></li>;
        })}
      </ul>
      <form onSubmit={send}>
        <label htmlFor="sb-chat">Message</label>
        <input id="sb-chat" placeholder="Type a message..." value={draft} onChange={(event) => setDraft(event.target.value)} onFocus={onFocus} />
        <button type="submit" aria-label="Send" data-testid="live-chat-send"><Icon d={I.send} /></button>
      </form>
    </aside>
  );
}
