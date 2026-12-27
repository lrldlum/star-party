// Pure chat sync + livestream chat rules (node-tested). Zero desyncs between any number of clients:
//  - messages are keyed by the server's monotonic id, kept in strict ascending order, never duplicated, whatever
//    order the WS echo, the POST reply and the catch-up poll arrive in;
//  - a delete is sticky (a stale copy can never bring a removed message back);
//  - a full-tail reconcile (after a reconnect / foreground return) replaces everything inside the tail window with
//    the server's copy, so missed deletes and missed messages both converge.
export type ChatMessage = {
  id: number;
  kind: string;
  body: string;
  display_name: string;
  user_id: number | null;
  created_at: string;
  deleted: boolean;
  party_id?: number;
  reports?: number;
};

function normalize(m: ChatMessage, prev?: ChatMessage): ChatMessage {
  if (prev?.deleted || m.deleted) return { ...m, deleted: true, body: "" };
  return m;
}

/** Merge incoming server messages into the list: dedupe by id, ascending, deletes sticky. Returns prev when unchanged. */
export function mergeMessages(prev: ChatMessage[], incoming: ChatMessage[] | null | undefined, deletedIds: Iterable<number> = []): ChatMessage[] {
  const del = new Set<number>(deletedIds);
  if (!incoming?.length && !del.size) return prev;
  const byId = new Map<number, ChatMessage>();
  for (const m of prev) byId.set(m.id, m);
  let changed = false;
  for (const raw of incoming || []) {
    if (!raw || typeof raw.id !== "number") continue;
    const old = byId.get(raw.id);
    const next = normalize(raw, old);
    if (!old || old.deleted !== next.deleted || old.body !== next.body || old.display_name !== next.display_name) {
      byId.set(raw.id, next);
      changed = true;
    }
  }
  for (const id of del) {
    const old = byId.get(id);
    if (old && !old.deleted) { byId.set(id, { ...old, deleted: true, body: "" }); changed = true; }
  }
  if (!changed) return prev;
  return [...byId.values()].sort((a, b) => a.id - b.id);
}

/** A delete event for one id. */
export function applyDelete(prev: ChatMessage[], id: number): ChatMessage[] {
  return mergeMessages(prev, [], [id]);
}

/**
 * Authoritative tail (the newest N messages from the server, ascending): every local message with an id inside the
 * tail window is replaced by the server's copy; local ids in the window the server no longer has are dropped.
 * Older messages (before the window) and newer ones (after it: arrived while the tail was in flight) are kept as they are.
 */
export function reconcileTail(prev: ChatMessage[], tail: ChatMessage[], deletedIds: Iterable<number> = []): ChatMessage[] {
  if (!tail.length) return mergeMessages(prev, [], deletedIds);
  const lo = Math.min(...tail.map((m) => m.id));
  const hi = Math.max(...tail.map((m) => m.id));
  // QA d8683d1 P2-1: a tail only speaks for ids in [lo, hi]. Anything newer arrived (WS / POST reply) after the tail
  // was read on the server and must be kept, or a slow tail response deletes fresh messages that the after_id
  // catch-up never refetches (Host missed 3/30 chat messages for up to 30 s under load).
  const keep = prev.filter((m) => m.id < lo || m.id > hi);
  // Deletes are never undone on the server: a delete we already applied stays applied even if this tail was
  // fetched a moment before the delete landed (stale response race).
  const known = new Set(tail.map((m) => m.id));
  const stickyDeleted = prev.filter((m) => m.deleted && known.has(m.id)).map((m) => m.id);
  const merged = mergeMessages(keep, tail, [...deletedIds, ...stickyDeleted]);
  // Identity: return prev when nothing changed, so FlatList does not re-render.
  if (merged.length === prev.length && merged.every((m, i) => m.id === prev[i].id && m.deleted === prev[i].deleted && m.body === prev[i].body)) return prev;
  return merged;
}

export const lastId = (list: ChatMessage[]) => (list.length ? list[list.length - 1].id : 0);

// ---- livestream look
export const NAME_COLORS = ["#62D6BE", "#9DB8FF", "#F7A8C8", "#C9E36B", "#FFD57A", "#B79CFF", "#8FD3FF"];
export const HOST_COLOR = "#644DC4";
export const NAME_COLORS_LIGHT = ["#0F766E", "#1D4ED8", "#BE185D", "#3F6212", "#A8540C", "#6D28D9", "#0369A1"];
export const HOST_COLOR_LIGHT = "#5B21B6";
export const NAME_COLORS_NIGHT = ["#FF0000", "#FF0000", "#FF0000", "#FF0000", "#FF0000", "#FF0000", "#FF0000"];

/** Deterministic guest name colour (the host is always pri). Light Mode uses darker inks for WCAG on white. */
export function nameColor(userId: number | null | undefined, isHost: boolean, appearance: "light" | "dark" | "night" = "dark"): string {
  if (appearance === "night") return "#FF0000";
  if (isHost) return appearance === "light" ? HOST_COLOR_LIGHT : HOST_COLOR;
  const n = Math.abs(Math.trunc(Number(userId) || 0));
  // small integer hash so neighbouring ids do not get neighbouring colours
  const h = (n * 2654435761) >>> 0;
  const palette = appearance === "light" ? NAME_COLORS_LIGHT : NAME_COLORS;
  return palette[h % palette.length];
}

export type SystemRow = { icon: "layers" | "star" | "users"; lead: string | null; rest: string };
/** System row: ic_layers + "Master updated" highlighted, ic_star for party starts, ic_users for joins/leaves. */
export function systemRow(body: string): SystemRow {
  if (body.startsWith("Master updated")) return { icon: "layers", lead: "Master updated", rest: body.slice("Master updated".length) };
  if (body.startsWith("Framing lock")) return { icon: "star", lead: null, rest: body };
  if (/\b(left|joined|was muted)\b/.test(body)) return { icon: "users", lead: null, rest: body };
  return { icon: "star", lead: null, rest: body };
}

// ---- QA P2-M2: scroll rules
export const NEAR_BOTTOM_PX = 80;

/** Within `threshold` px of the end of the feed. */
export function isNearBottom(m: { contentHeight: number; layoutHeight: number; offsetY: number }, threshold = NEAR_BOTTOM_PX): boolean {
  return m.contentHeight - (m.offsetY + m.layoutHeight) <= threshold;
}

/**
 * What to do when the list grew: auto-scroll only when the reader is already near the bottom, or right after their
 * own send. Otherwise keep the position and count the new messages for the "New messages ↓" chip.
 */
export function onNewMessages(state: { nearBottom: boolean; justSent: boolean; unseen: number }, added: ChatMessage[], myUserId: number | null) {
  if (!added.length) return { scroll: false, unseen: state.unseen };
  if (state.nearBottom || state.justSent) return { scroll: true, unseen: 0 };
  const others = added.filter((m) => m.kind !== "chat" || m.user_id !== myUserId).length;
  return { scroll: false, unseen: state.unseen + others };
}

/** New messages (by id) present in next but not in prev. */
export function addedSince(prev: ChatMessage[], next: ChatMessage[]): ChatMessage[] {
  if (next === prev) return [];
  const top = lastId(prev);
  return next.filter((m) => m.id > top);
}

export const newMessagesLabel = (n: number) => (n > 0 ? `${n} new message${n === 1 ? "" : "s"} ↓` : "New messages ↓");

/** Character counter appears only within 40 characters of the limit. */
export const showCounter = (len: number, max: number) => len >= max - 40;
