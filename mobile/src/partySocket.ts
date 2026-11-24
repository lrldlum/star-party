// One websocket per party room for the whole app, however many screens or effects subscribe (the room page was
// opening two: every live preview was then loaded twice). Reconnects with backoff after the tunnel or Wi-Fi drops,
// stops on 4403 (not a member: left / never joined), closes when the last subscriber leaves.
// Zero-desync (Nov 23 2026): every (re)open fires onOpen so screens re-fetch the authoritative party + chat tail;
// a dead (4403) room is replaced by the next subscribe (e.g. after re-joining); reconnectNow() skips the backoff when
// the app comes back to the foreground / the tab becomes visible.

type Listener = { onMessage: (data: any) => void; onOpen?: () => void; onClose?: (code: number | undefined) => void };
type Room = { listeners: Set<Listener>; ws: WebSocket | null; retry: any; tries: number; closed: boolean; dead: boolean; deps: SocketDeps };

export type SocketDeps = {
  url: () => Promise<string>; // ws(s)://server
  token: () => Promise<string | null>;
  WebSocketImpl?: typeof WebSocket;
  setTimer?: (fn: () => void, ms: number) => ReturnType<typeof setTimeout>;
  clearTimer?: (t: any) => void;
};

const rooms = new Map<string, Room>();

export function openRooms() { return [...rooms.entries()].filter(([, r]) => r.ws).length; }
export function isRoomOpen(id: string) { const r = rooms.get(id); return !!r && !!r.ws && r.ws.readyState === 1; }

export function subscribeParty(id: string, l: Listener, deps: SocketDeps): () => void {
  let room = rooms.get(id);
  if (room && room.dead) {
    // 4403 earlier (left the party / not yet a member): a new subscribe after (re)joining gets a fresh socket.
    rooms.delete(id);
    room = undefined;
  }
  if (!room) {
    room = { listeners: new Set(), ws: null, retry: null, tries: 0, closed: false, dead: false, deps };
    rooms.set(id, room);
    void connect(id, room, deps);
  }
  const mine = room;
  mine.listeners.add(l);
  if (mine.ws && mine.ws.readyState === 1) l.onOpen?.();
  return () => {
    mine.listeners.delete(l);
    if (mine.listeners.size) return;
    mine.closed = true;
    if (mine.retry) (mine.deps.clearTimer ?? clearTimeout)(mine.retry);
    try { mine.ws?.close(); } catch { /* already closed */ }
    if (rooms.get(id) === mine) rooms.delete(id);
  };
}

/** Foreground / tab-visible again: reconnect at once instead of waiting out the backoff (no-op when open). */
export function reconnectNow(id: string) {
  const room = rooms.get(id);
  if (!room || room.closed || room.dead || room.ws) return false;
  if (room.retry) (room.deps.clearTimer ?? clearTimeout)(room.retry);
  room.retry = null;
  room.tries = 0;
  void connect(id, room, room.deps);
  return true;
}

async function connect(id: string, room: Room, deps: SocketDeps) {
  if (room.closed || room.dead) return;
  const later = () => {
    if (room.closed || room.dead) return;
    const t = deps.setTimer ?? setTimeout;
    room.retry = t(() => { room.retry = null; void connect(id, room, deps); }, Math.min(15000, 1000 * 2 ** room.tries++));
  };
  try {
    const base = await deps.url();
    const token = await deps.token();
    if (room.closed || room.dead) return;
    const WS = deps.WebSocketImpl ?? WebSocket;
    const ws = new WS(`${base.replace(/^http/, "ws").replace(/\/$/, "")}/ws/parties/${id}`);
    room.ws = ws;
    ws.onopen = () => {
      room.tries = 0;
      if (token) ws.send(JSON.stringify({ type: "auth", token }));
      for (const l of room.listeners) l.onOpen?.();
    };
    ws.onmessage = (e: any) => {
      let data: any = null;
      try { data = JSON.parse(String(e.data)); } catch { data = e.data; }
      for (const l of room.listeners) l.onMessage(data);
    };
    ws.onerror = () => {};
    ws.onclose = (e: any) => {
      if (room.ws === ws) room.ws = null;
      if (room.closed) return;
      for (const l of room.listeners) l.onClose?.(e?.code);
      if (e?.code === 4403) { room.dead = true; return; }
      later();
    };
  } catch {
    later();
  }
}
