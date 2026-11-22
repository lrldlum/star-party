// One websocket per party room for the whole app, however many screens or effects subscribe (the room page was
// opening two: every live preview was then loaded twice). Reconnects with backoff after the tunnel or Wi-Fi drops,
// stops for good on 4403 (not a member), closes when the last subscriber leaves.

type Listener = { onMessage: (data: any) => void; onOpen?: () => void };
type Room = { listeners: Set<Listener>; ws: WebSocket | null; retry: any; tries: number; closed: boolean };

export type SocketDeps = {
  url: () => Promise<string>; // ws(s)://server
  token: () => Promise<string | null>;
  WebSocketImpl?: typeof WebSocket;
  setTimer?: (fn: () => void, ms: number) => ReturnType<typeof setTimeout>;
};

const rooms = new Map<string, Room>();

export function openRooms() { return [...rooms.entries()].filter(([, r]) => r.ws).length; }

export function subscribeParty(id: string, l: Listener, deps: SocketDeps): () => void {
  let room = rooms.get(id);
  if (!room) {
    room = { listeners: new Set(), ws: null, retry: null, tries: 0, closed: false };
    rooms.set(id, room);
    void connect(id, room, deps);
  }
  room.listeners.add(l);
  if (room.ws && room.ws.readyState === 1) l.onOpen?.();
  return () => {
    const r = rooms.get(id);
    if (!r) return;
    r.listeners.delete(l);
    if (r.listeners.size) return;
    r.closed = true;
    if (r.retry) clearTimeout(r.retry);
    try { r.ws?.close(); } catch { /* already closed */ }
    rooms.delete(id);
  };
}

async function connect(id: string, room: Room, deps: SocketDeps) {
  if (room.closed) return;
  const later = () => {
    if (room.closed) return;
    const t = deps.setTimer ?? setTimeout;
    room.retry = t(() => { room.retry = null; void connect(id, room, deps); }, Math.min(15000, 1000 * 2 ** room.tries++));
  };
  try {
    const base = await deps.url();
    const token = await deps.token();
    if (room.closed) return;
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
      if (room.closed || e?.code === 4403) return;
      later();
    };
  } catch {
    later();
  }
}
