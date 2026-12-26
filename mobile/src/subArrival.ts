/** Live-arrival moments: detect a newly accepted sub, format the quiet toast, coalesce bursts. */

export const ARRIVAL_TOAST_MS = 3500;
export const ARRIVAL_CROSSFADE_MS = 350;
export const ARRIVAL_MUTE_KEY = "sp-arrival-toasts";
export const ARRIVAL_TOAST_Z = 20;
export const ARRIVAL_MORE_Z = 30;
export const ARRIVAL_DIALOG_Z = 40;

export type LatestAccepted = {
  sub_number?: number | null;
  frame_count?: number | null;
  sub_id?: string | null;
  display_name?: string | null;
  name?: string | null;
  exposure_s?: number | null;
  revision?: number | null;
  received_at?: string | null;
};

export type ArrivalSnapshot = {
  identity: string | null;
  accepted: number;
  revision: number;
  latest: LatestAccepted | null;
  ready: boolean;
};

export type ArrivalToast = {
  text: string;
  count: number;
  latest: LatestAccepted | null;
  shownAt: number;
};

export type ArrivalState = {
  primed: boolean;
  identity: string | null;
  accepted: number;
  revision: number;
  latestId: string | null;
  toast: ArrivalToast | null;
  pending: number;
};

export const emptyArrivalState = (): ArrivalState => ({
  primed: false,
  identity: null,
  accepted: 0,
  revision: 0,
  latestId: null,
  toast: null,
  pending: 0,
});

export function prefersReducedMotion(media?: { matches?: boolean } | null): boolean {
  if (media && typeof media.matches === "boolean") return media.matches;
  try {
    const match = (globalThis as { matchMedia?: (q: string) => { matches: boolean } }).matchMedia;
    return !!match?.("(prefers-reduced-motion: reduce)")?.matches;
  } catch {
    return false;
  }
}

export function crossfadeDurationMs(reduced = prefersReducedMotion()): number {
  return reduced ? 0 : ARRIVAL_CROSSFADE_MS;
}

export function readArrivalMuted(store?: { getItem(key: string): string | null } | null): boolean {
  try {
    const raw = (store ?? (globalThis as { localStorage?: { getItem(key: string): string | null } }).localStorage)?.getItem(ARRIVAL_MUTE_KEY);
    return raw === "0" || raw === "mute" || raw === "off";
  } catch {
    return false;
  }
}

export function writeArrivalMuted(muted: boolean, store?: { setItem(key: string, value: string): void } | null): void {
  try {
    (store ?? (globalThis as { localStorage?: { setItem(key: string, value: string): void } }).localStorage)?.setItem(
      ARRIVAL_MUTE_KEY,
      muted ? "0" : "1",
    );
  } catch {
    /* preference is optional */
  }
}

export function formatExposureSeconds(exposure: number | null | undefined): string | null {
  if (exposure == null || !Number.isFinite(Number(exposure))) return null;
  const seconds = Math.round(Number(exposure));
  return `+${seconds}s`;
}

export function contributorLabel(latest: LatestAccepted | null | undefined): string {
  const named = (latest?.display_name || latest?.name || "").trim();
  return named || "a member";
}

export function formatArrivalLead(latest: LatestAccepted | null | undefined, count = 1): string {
  const sub = Number(latest?.sub_number ?? latest?.frame_count ?? 0) || 0;
  const who = contributorLabel(latest);
  const core = sub > 0 ? `Sub #${sub} from ${who}` : `New sub from ${who}`;
  if (count > 1) return `${count} new subs · latest ${core}`;
  return core;
}

export function formatArrivalToast(latest: LatestAccepted | null | undefined, count = 1): string {
  const exposure = formatExposureSeconds(latest?.exposure_s ?? null);
  const lead = formatArrivalLead(latest, count);
  return exposure ? `${lead} · ${exposure}` : lead;
}

function stackIdentityOf(stack: any): string | null {
  if (!stack) return null;
  if (stack.engine_stack_id) return `engine:${stack.engine_stack_id}`;
  if (stack.target_id != null) return `target:${stack.target_id}`;
  return null;
}

export function snapshotFromLive(stack: any, telemetry?: { latest_accepted?: LatestAccepted | null; preview?: { version?: number | null } | null; totals?: { frames_accepted?: number | null } | null } | null): ArrivalSnapshot {
  const latest = (stack?.latest_accepted || telemetry?.latest_accepted || null) as LatestAccepted | null;
  const accepted = Number(stack?.accepted_count ?? telemetry?.totals?.frames_accepted ?? latest?.frame_count ?? latest?.sub_number ?? 0) || 0;
  const revision = Number(stack?.preview_version ?? stack?.stack_version ?? telemetry?.preview?.version ?? latest?.revision ?? 0) || 0;
  const ready = stack != null || telemetry != null;
  return {
    identity: stackIdentityOf(stack) || (telemetry ? "telemetry" : null),
    accepted,
    revision,
    latest,
    ready,
  };
}

function latestKey(latest: LatestAccepted | null, accepted: number, revision: number): string {
  if (latest?.sub_id) return `id:${latest.sub_id}`;
  if (latest?.received_at) return `at:${latest.received_at}:${latest.sub_number ?? accepted}`;
  return `n:${accepted}:r:${revision}`;
}

/** First ready snapshot is the baseline (opening a party with 24 subs must not toast). */
export function observeArrival(state: ArrivalState, snap: ArrivalSnapshot, now = Date.now(), muted = false): ArrivalState {
  let next = state.toast && now - state.toast.shownAt >= ARRIVAL_TOAST_MS ? { ...state, toast: null, pending: 0 } : { ...state };
  if (!snap.ready) return next;
  if (!next.primed) {
    return {
      primed: true,
      identity: snap.identity,
      accepted: snap.accepted,
      revision: snap.revision,
      latestId: latestKey(snap.latest, snap.accepted, snap.revision),
      toast: null,
      pending: 0,
    };
  }
  if (snap.identity && next.identity && snap.identity !== next.identity) {
    return {
      primed: true,
      identity: snap.identity,
      accepted: snap.accepted,
      revision: snap.revision,
      latestId: latestKey(snap.latest, snap.accepted, snap.revision),
      toast: null,
      pending: 0,
    };
  }
  const key = latestKey(snap.latest, snap.accepted, snap.revision);
  const grew = snap.accepted > next.accepted;
  const newer = key !== next.latestId && (snap.accepted >= next.accepted) && (snap.revision >= next.revision || grew);
  if (!grew && !newer) {
    return {
      ...next,
      identity: snap.identity ?? next.identity,
      accepted: Math.max(next.accepted, snap.accepted),
      revision: Math.max(next.revision, snap.revision),
    };
  }
  const added = Math.max(1, snap.accepted - next.accepted);
  const pending = (next.toast ? next.pending : 0) + added;
  const toast: ArrivalToast | null = muted ? null : {
    text: formatArrivalToast(snap.latest ?? { sub_number: snap.accepted, frame_count: snap.accepted }, pending),
    count: pending,
    latest: snap.latest,
    shownAt: now,
  };
  return {
    primed: true,
    identity: snap.identity ?? next.identity,
    accepted: snap.accepted,
    revision: snap.revision,
    latestId: key,
    toast,
    pending: muted ? 0 : pending,
  };
}

export function dismissArrival(state: ArrivalState): ArrivalState {
  return { ...state, toast: null, pending: 0 };
}

export const ARRIVAL_CSS = `
:root {
  --sp-arrival-toast-bg: rgba(16, 18, 24, 0.62);
  --sp-arrival-toast-fg: #F5F5F7;
  --sp-arrival-toast-border: rgba(255, 255, 255, 0.10);
  --sp-arrival-toast-muted: rgba(245, 245, 247, 0.62);
  --sp-arrival-toast-dot: #30D158;
  --sp-arrival-toast-dot-alt: #62D6BE;
  --sp-arrival-toast-delta: #F2A65E;
  --sp-arrival-toast-z: 20;
  --sp-arrival-toast-ms: 3500ms;
  --sp-arrival-crossfade-ms: 350ms;
  --sp-arrival-toast-radius: 16px;
  --sp-arrival-toast-height: 32px;
  --sp-arrival-toast-pad-x: 13px;
  --sp-arrival-toast-size: 12px;
  --sp-arrival-toast-blur: blur(30px) saturate(170%);
  --sp-arrival-toast-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.10), 0 8px 28px rgba(0, 0, 0, 0.32);
  --sp-arrival-toast-top: 72px;
}
html.night {
  --sp-arrival-toast-bg: rgba(18, 0, 0, 0.72);
  --sp-arrival-toast-fg: #FF0000;
  --sp-arrival-toast-border: rgba(255, 0, 0, 0.28);
  --sp-arrival-toast-muted: #C40000;
  --sp-arrival-toast-dot: #FF0000;
  --sp-arrival-toast-dot-alt: #FF0000;
  --sp-arrival-toast-delta: #FF0000;
  --sp-arrival-toast-shadow: inset 0 0 0 1px rgba(255, 0, 0, 0.22), 0 8px 28px rgba(0, 0, 0, 0.45);
}
@media (prefers-reduced-motion: reduce) {
  :root { --sp-arrival-crossfade-ms: 0ms; }
}
.sp-arrival-toast {
  position: fixed;
  top: var(--sp-arrival-toast-top);
  left: 50%;
  transform: translateX(-50%);
  z-index: var(--sp-arrival-toast-z);
  pointer-events: none;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: var(--sp-arrival-toast-height);
  max-width: min(420px, calc(100vw - 24px));
  padding: 0 var(--sp-arrival-toast-pad-x);
  border-radius: var(--sp-arrival-toast-radius);
  background: var(--sp-arrival-toast-bg);
  color: var(--sp-arrival-toast-fg);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", Inter, system-ui, sans-serif;
  font-size: var(--sp-arrival-toast-size);
  font-weight: 560;
  letter-spacing: -0.01em;
  font-variant-numeric: tabular-nums;
  line-height: 1;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  -webkit-backdrop-filter: var(--sp-arrival-toast-blur);
  backdrop-filter: var(--sp-arrival-toast-blur);
  box-shadow: var(--sp-arrival-toast-shadow);
}
.sp-arrival-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: 0 0 auto;
  background: var(--sp-arrival-toast-dot);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--sp-arrival-toast-dot) 22%, transparent);
}
.sp-arrival-delta {
  color: var(--sp-arrival-toast-delta);
  font-variant-numeric: tabular-nums;
  font-weight: 650;
}
.sp-arrival-mute {
  position: fixed;
  top: calc(var(--sp-arrival-toast-top) + 40px);
  right: 12px;
  z-index: 21;
  pointer-events: auto;
  height: var(--sp-arrival-toast-height);
  padding: 0 11px;
  border: 0;
  border-radius: var(--sp-arrival-toast-radius);
  background: var(--sp-arrival-toast-bg);
  color: var(--sp-arrival-toast-muted);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", Inter, system-ui, sans-serif;
  font-size: 11px;
  font-weight: 560;
  font-variant-numeric: tabular-nums;
  -webkit-backdrop-filter: var(--sp-arrival-toast-blur);
  backdrop-filter: var(--sp-arrival-toast-blur);
  box-shadow: var(--sp-arrival-toast-shadow);
}
.sp-arrival-crossfade {
  position: relative;
  width: 100%;
  height: 100%;
}
.sp-arrival-crossfade img,
.sp-arrival-crossfade [data-arrival-layer] {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: contain;
  transition: opacity var(--sp-arrival-crossfade-ms) linear;
}
`.trim();

export function ensureArrivalTokens(doc?: Document | null): void {
  try {
    const documentRef = doc ?? (globalThis as { document?: Document }).document;
    if (!documentRef?.head) return;
    if (documentRef.getElementById("sp-arrival-style")) return;
    const style = documentRef.createElement("style");
    style.id = "sp-arrival-style";
    style.textContent = ARRIVAL_CSS;
    documentRef.head.appendChild(style);
  } catch {
    /* native has no DOM */
  }
}
