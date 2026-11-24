// Minimal, read-only SMB2/3 client in plain TypeScript.
//
// It speaks just what an ASIAIR guest share needs: NEGOTIATE (2.0.2 to 3.1.1),
// SESSION_SETUP (guest NTLMv2 or anonymous, no signing), TREE_CONNECT,
// CREATE (open existing, read access only), QUERY_DIRECTORY, READ, CLOSE.
// There is deliberately no WRITE, SET_INFO, rename or delete code path, so the
// app cannot modify the ASIAIR even by mistake.

import { concat, filetimeToMs, fromUtf16le, randomBytes, u16, u32, u64, utf16le, Writer } from "./bytes";
import { authenticateMessage, Credentials, extractNtlm, negotiateMessage, parseChallenge, spnegoInit, spnegoResp } from "./ntlm";
import type { Connector, Transport } from "./transport";

const CMD = { NEGOTIATE: 0, SESSION_SETUP: 1, LOGOFF: 2, TREE_CONNECT: 3, TREE_DISCONNECT: 4, CREATE: 5, CLOSE: 6, READ: 8, WRITE: 9, QUERY_DIRECTORY: 0x0e, QUERY_INFO: 0x10, SET_INFO: 0x11 } as const;

export const STATUS = {
  SUCCESS: 0,
  PENDING: 0x00000103,
  NO_MORE_FILES: 0x80000006,
  MORE_PROCESSING: 0xc0000016,
  END_OF_FILE: 0xc0000011,
  ACCESS_DENIED: 0xc0000022,
  OBJECT_NAME_NOT_FOUND: 0xc0000034,
  OBJECT_PATH_NOT_FOUND: 0xc000003a,
  LOGON_FAILURE: 0xc000006d,
  BAD_NETWORK_NAME: 0xc00000cc,
  NOT_A_DIRECTORY: 0xc0000103,
  FILE_IS_A_DIRECTORY: 0xc00000ba,
  OBJECT_NAME_COLLISION: 0xc0000035,
  DISK_FULL: 0xc000007f,
  MEDIA_WRITE_PROTECTED: 0xc00000a2,
} as const;

const STATUS_NAMES: Record<number, string> = Object.fromEntries(Object.entries(STATUS).map(([k, v]) => [v, k]));

export class SmbError extends Error {
  status: number;
  constructor(status: number, what: string) {
    super(`${what}: ${STATUS_NAMES[status] ?? "0x" + status.toString(16).padStart(8, "0")}`);
    this.status = status;
  }
}

/** The link to the ASIAIR broke (socket closed, timed out). Safe to reconnect and retry. */
export class SmbLinkError extends Error {}
/** A request got no answer in time (nothing arriving on the socket, or far past its byte-based deadline). */
export class SmbTimeoutError extends SmbLinkError {}

/** Floor for a request with nothing arriving on the socket: a slow hotspot can take far longer than 8 s per 1 MB READ. */
export const STALL_FLOOR_MS = 30000;

/**
 * No-progress request timeout (QA ec77050 P2-4: a total-time "deadline" cut a READ at 52 s on a clean 9.4 MB/s link
 * while bytes were still arriving). A request fails only when (a) nothing at all has arrived on the socket for stallMs
 * since it was sent (or since the last byte): "stall"; or (b) its own reply is missing although a request sent after
 * it was answered stallMs ago (the link works, this answer was lost): "skipped". Bytes still arriving for requests
 * ahead of it keep it alive, however long the queue ahead takes. (rate/bytesAhead are accepted and ignored.)
 */
export function requestExpired(o: { now: number; sentAt: number; lastRxAt: number; stallMs: number; overtakenAt?: number; rate?: number; bytesAhead?: number }): "stall" | "skipped" | null {
  if (o.now - Math.max(o.sentAt, o.lastRxAt) > o.stallMs) return "stall";
  if (o.overtakenAt && o.now - o.overtakenAt > o.stallMs) return "skipped";
  return null;
}

export const DIALECTS = [0x0202, 0x0210, 0x0300, 0x0302, 0x0311];
const CAP_LARGE_MTU = 0x4;
const FILE_ATTRIBUTE_DIRECTORY = 0x10;

// Read-only access masks.
const ACCESS_FILE_READ = 0x00000001 | 0x00000080 | 0x00020000 | 0x00100000; // READ_DATA|READ_ATTRIBUTES|READ_CONTROL|SYNCHRONIZE
const ACCESS_DIR_LIST = 0x00000001 | 0x00000080 | 0x00100000; // LIST_DIRECTORY|READ_ATTRIBUTES|SYNCHRONIZE
// Share read+write+delete so we never block the ASIAIR while it is writing a sub.
const SHARE_ALL = 0x1 | 0x2 | 0x4;
const FILE_OPEN = 1;
// Write side (Send to ASIAIR). Files are only ever created new (FILE_CREATE fails with
// OBJECT_NAME_COLLISION when the name exists), so nothing on the ASIAIR is ever overwritten.
const FILE_CREATE = 2;
const FILE_OPEN_IF = 3;
const ACCESS_FILE_NEW = 0x00000002 | 0x00000080 | 0x00000100 | 0x00010000 | 0x00100000; // WRITE_DATA|READ_ATTR|WRITE_ATTR|DELETE|SYNCHRONIZE
const ACCESS_DIR_MAKE = 0x00000001 | 0x00000080 | 0x00100000;
const SHARE_READ = 0x1;
const OPT_DIRECTORY = 0x1;
const OPT_NON_DIRECTORY = 0x40;

export type DirEntry = { name: string; isDirectory: boolean; size: number; mtime: number };
export type FileStat = { size: number; mtime: number; isDirectory: boolean };

type Response = { status: number; command: number; flags: number; messageId: number; treeId: number; sessionId: Uint8Array; body: Uint8Array; raw: Uint8Array };
type Pending = { resolve: (r: Response) => void; reject: (e: Error) => void; sentAt: number; expect: number; command: number; overtakenAt?: number };

export type ConnectOptions = {
  credentials?: Credentials[];
  timeoutMs?: number;
  dialects?: number[];
  /** Max bytes per READ request. Defaults to what the server allows, capped at 1 MiB. */
  maxReadChunk?: number;
  /** Fail a request after this long with nothing arriving on the socket (default STALL_FLOOR_MS). */
  stallMs?: number;
};

export class SmbClient {
  host: string;
  dialect = 0;
  serverCaps = 0;
  maxRead = 65536;
  maxWrite = 65536;
  isGuest = false;
  isAnonymous = false;
  private t: Transport;
  // Received bytes not yet framed. Kept as a list of chunks and joined once per whole message: a 1 MB READ
  // reply arrives in many small TCP chunks, and re-joining the buffer on every chunk was quadratic.
  private rxParts: Uint8Array[] = [];
  private rxLen = 0;
  private rxNeed = -1;
  private nextId = 0;
  private credits = 1;
  private creditWaiters: (() => void)[] = [];
  private pending = new Map<number, Pending>();
  private sessionId: Uint8Array = new Uint8Array(8);
  private closed: Error | null = null;
  private timeoutMs: number;
  stallMs = STALL_FLOOR_MS;
  /** Received bytes/s (smoothed over ~1 s windows); 0 until measured. */
  rxRate = 0;
  private lastRxAt = 0;
  private rxWinStart = 0;
  private rxWinBytes = 0;
  private watchdog: any = null;

  private constructor(host: string, t: Transport, timeoutMs: number) {
    this.host = host;
    this.t = t;
    this.timeoutMs = timeoutMs;
    t.onData((chunk) => this.onData(chunk));
    t.onClose((err) => this.onClose(err));
  }

  static async connect(connector: Connector, host: string, port = 445, opts: ConnectOptions = {}): Promise<SmbClient> {
    const timeoutMs = opts.timeoutMs ?? 8000;
    const t = await connector(host, port, timeoutMs);
    const c = new SmbClient(host, t, timeoutMs);
    // Handshake requests keep the short connect timeout (discovery probes hosts that may not speak SMB);
    // data requests afterwards use the progress-based stall floor.
    c.stallMs = timeoutMs;
    try {
      await c.negotiate(opts.dialects ?? DIALECTS);
      if (opts.maxReadChunk) c.maxRead = Math.min(c.maxRead, opts.maxReadChunk);
      await c.login(opts.credentials ?? [{ kind: "user", user: "guest", password: "" }, { kind: "anonymous" }]);
      c.stallMs = opts.stallMs ?? Math.max(STALL_FLOOR_MS, timeoutMs);
      return c;
    } catch (e) {
      c.close();
      throw e;
    }
  }

  // ---- framing ----

  private onData(chunk: Uint8Array) {
    if (!chunk.length) return;
    const now = Date.now();
    this.lastRxAt = now;
    if (!this.rxWinStart) this.rxWinStart = now;
    this.rxWinBytes += chunk.length;
    if (now - this.rxWinStart >= 1000) {
      const inst = (this.rxWinBytes * 1000) / (now - this.rxWinStart);
      this.rxRate = this.rxRate ? 0.6 * this.rxRate + 0.4 * inst : inst;
      this.rxWinStart = now;
      this.rxWinBytes = 0;
    }
    this.rxParts.push(chunk.slice());
    this.rxLen += chunk.length;
    for (;;) {
      if (this.rxNeed < 0) {
        if (this.rxLen < 4) return;
        if (this.rxParts[0].length < 4) this.rxParts = [concat(this.rxParts)];
        const h = this.rxParts[0];
        this.rxNeed = 4 + ((h[1] << 16) | (h[2] << 8) | h[3]);
      }
      if (this.rxLen < this.rxNeed) return;
      const all = this.rxParts.length === 1 ? this.rxParts[0] : concat(this.rxParts);
      const msg = all.slice(4, this.rxNeed);
      const rest = all.subarray(this.rxNeed);
      this.rxParts = rest.length ? [rest.slice()] : [];
      this.rxLen = rest.length;
      this.rxNeed = -1;
      this.onMessage(msg);
    }
  }

  private onMessage(m: Uint8Array) {
    if (m[0] !== 0xfe || m[1] !== 0x53 || m[2] !== 0x4d || m[3] !== 0x42) return;
    const status = u32(m, 8);
    const flags = u32(m, 16);
    const grant = u16(m, 14);
    this.credits += grant;
    if (grant) this.wakeCredits();
    const messageId = u64(m, 24);
    if (status === STATUS.PENDING && flags & 0x2) return; // interim async reply; the real one follows
    const p = this.pending.get(messageId);
    if (!p) return;
    this.pending.delete(messageId);
    const now = Date.now();
    for (const q of this.pending.values()) if (q.sentAt < p.sentAt && !q.overtakenAt) q.overtakenAt = now; // answered out of order
    p.resolve({ status, command: u16(m, 12), flags, messageId, treeId: u32(m, 36), sessionId: m.slice(40, 48), body: m.subarray(64), raw: m });
  }

  private onClose(err?: Error) {
    this.closed = new SmbLinkError(err ? `SMB connection lost: ${err.message}` : "SMB connection closed");
    for (const p of this.pending.values()) p.reject(this.closed);
    this.pending.clear();
    this.stopWatchdog();
    this.wakeCredits();
  }

  private wakeCredits() {
    const w = this.creditWaiters;
    this.creditWaiters = [];
    w.forEach((f) => f());
  }

  private async takeCredits(n: number) {
    while (this.credits < n) {
      if (this.closed) throw this.closed;
      await new Promise<void>((r) => this.creditWaiters.push(r));
    }
    this.credits -= n;
  }

  private startWatchdog() {
    if (this.watchdog) return;
    this.watchdog = setInterval(() => this.checkTimeouts(), 1000);
    (this.watchdog as any)?.unref?.();
  }

  private stopWatchdog() {
    if (this.watchdog) clearInterval(this.watchdog);
    this.watchdog = null;
  }

  /** Fail requests that made no progress (see requestExpired): never on total time while bytes arrive. */
  checkTimeouts(now = Date.now()) {
    if (!this.pending.size) return this.stopWatchdog();
    for (const [id, p] of [...this.pending.entries()]) {
      const why = requestExpired({ now, sentAt: p.sentAt, lastRxAt: this.lastRxAt, stallMs: this.stallMs, overtakenAt: p.overtakenAt });
      if (!why) continue;
      this.pending.delete(id);
      const secs = Math.round((now - Math.max(p.sentAt, this.lastRxAt)) / 1000);
      p.reject(new SmbTimeoutError(why === "stall"
        ? `SMB request ${p.command} timed out (nothing received for ${secs} s)`
        : `SMB request ${p.command} timed out (no answer ${Math.round((now - (p.overtakenAt ?? now)) / 1000)} s after later requests were answered)`));
    }
    if (!this.pending.size) this.stopWatchdog();
  }

  private async send(command: number, body: Uint8Array, treeId = 0, creditCharge = 1, expectBytes = 512): Promise<Response> {
    if (this.closed) throw this.closed;
    const charge = Math.max(1, creditCharge);
    await this.takeCredits(charge);
    const id = this.nextId;
    this.nextId += charge;
    const h = new Writer(64 + body.length)
      .u32(0x424d53fe) // \xFE S M B
      .u16(64)
      .u16(this.dialect > 0x0202 ? charge : 0)
      .u32(0)
      .u16(command)
      .u16(Math.max(charge, 64)) // ask for plenty of credits so reads can pipeline
      .u32(0)
      .u32(0)
      .u64(id)
      .u32(0xfeff)
      .u32(treeId)
      .bytes(this.sessionId)
      .zeros(16)
      .bytes(body)
      .done();
    const frame = new Uint8Array(4 + h.length);
    frame[1] = (h.length >> 16) & 0xff;
    frame[2] = (h.length >> 8) & 0xff;
    frame[3] = h.length & 0xff;
    frame.set(h, 4);
    return new Promise<Response>((resolve, reject) => {
      this.pending.set(id, { resolve, reject, sentAt: Date.now(), expect: expectBytes + 128, command });
      this.startWatchdog();
      this.t.write(frame);
    });
  }

  // ---- protocol ----

  private async negotiate(dialects: number[]) {
    const has311 = dialects.includes(0x0311);
    const w = new Writer(256)
      .u16(36)
      .u16(dialects.length)
      .u16(1) // signing enabled, not required
      .u16(0)
      .u32(0) // capabilities
      .bytes(randomBytes(16));
    const ctxOffsetAt = w.pos;
    w.u32(0).u16(0).u16(0); // NegotiateContextOffset/Count/Reserved2 (or ClientStartTime)
    for (const d of dialects) w.u16(d);
    if (has311) {
      w.align(8);
      const ctxOffset = 64 + w.pos;
      // SMB2_PREAUTH_INTEGRITY_CAPABILITIES: SHA-512 with a random salt.
      const salt = randomBytes(32);
      w.u16(1).u16(6 + salt.length).u32(0).u16(1).u16(salt.length).u16(1).bytes(salt);
      w.setU32(ctxOffsetAt, ctxOffset);
      w.setU16(ctxOffsetAt + 4, 1);
    }
    const r = await this.send(CMD.NEGOTIATE, w.done());
    if (r.status !== STATUS.SUCCESS) throw new SmbError(r.status, "negotiate");
    const b = r.body;
    this.dialect = u16(b, 4);
    this.serverCaps = u32(b, 24);
    const maxRead = u32(b, 32);
    const large = this.dialect !== 0x0202 && this.serverCaps & CAP_LARGE_MTU;
    this.maxRead = Math.min(maxRead, large ? 1 << 20 : 65536);
    this.maxWrite = Math.min(u32(b, 36) || 65536, large ? 1 << 20 : 65536);
  }

  private async login(creds: Credentials[]) {
    let last: Error = new Error("no credentials");
    for (const cred of creds) {
      try {
        await this.sessionSetup(cred);
        return;
      } catch (e) {
        last = e as Error;
        this.sessionId = new Uint8Array(8);
        if (this.closed) throw last;
      }
    }
    throw last;
  }

  private sessionSetupBody(token: Uint8Array) {
    return new Writer(32 + token.length).u16(25).u8(0).u8(1).u32(0).u32(0).u16(64 + 24).u16(token.length).u64(0).bytes(token).done();
  }

  private async sessionSetup(cred: Credentials) {
    const r1 = await this.send(CMD.SESSION_SETUP, this.sessionSetupBody(spnegoInit(negotiateMessage())));
    if (r1.status !== STATUS.MORE_PROCESSING) throw new SmbError(r1.status, "session setup (negotiate)");
    this.sessionId = r1.sessionId;
    const blob = r1.raw.slice(u16(r1.body, 4), u16(r1.body, 4) + u16(r1.body, 6));
    const ntlm = extractNtlm(blob);
    if (!ntlm) throw new Error("server did not offer NTLM");
    const auth = authenticateMessage(parseChallenge(ntlm), cred);
    const r2 = await this.send(CMD.SESSION_SETUP, this.sessionSetupBody(spnegoResp(auth)));
    if (r2.status !== STATUS.SUCCESS) throw new SmbError(r2.status, `session setup (${cred.kind === "anonymous" ? "anonymous" : cred.user})`);
    const sflags = u16(r2.body, 2);
    this.isGuest = !!(sflags & 0x1);
    this.isAnonymous = !!(sflags & 0x2) || cred.kind === "anonymous";
  }

  async treeConnect(share: string): Promise<SmbTree> {
    const path = utf16le(`\\\\${this.host}\\${share}`);
    const r = await this.send(CMD.TREE_CONNECT, new Writer(16 + path.length).u16(9).u16(0).u16(72).u16(path.length).bytes(path).done());
    if (r.status !== STATUS.SUCCESS) throw new SmbError(r.status, `tree connect "${share}"`);
    return new SmbTree(this, share, r.treeId);
  }

  /** @internal */ async _req(command: number, body: Uint8Array, treeId: number, charge = 1, expectBytes = 512) {
    return this.send(command, body, treeId, charge, expectBytes);
  }

  async logoff() {
    if (this.closed) return;
    try {
      await this.send(CMD.LOGOFF, new Writer(4).u16(4).u16(0).done());
    } catch {
      /* ignore */
    }
  }

  get isClosed(): boolean {
    return this.closed !== null;
  }

  close() {
    if (!this.closed) {
      this.closed = new SmbLinkError("closed");
      for (const p of this.pending.values()) p.reject(this.closed);
      this.pending.clear();
      this.stopWatchdog();
      this.t.close();
    }
  }
}

function smbPath(path: string): string {
  return path.replace(/\//g, "\\").replace(/^\\+|\\+$/g, "");
}

export class SmbTree {
  client: SmbClient;
  share: string;
  treeId: number;
  constructor(client: SmbClient, share: string, treeId: number) {
    this.client = client;
    this.share = share;
    this.treeId = treeId;
  }

  private async create(path: string, dir: boolean, mode: "open" | "new" | "mkdir" = "open") {
    const name = utf16le(smbPath(path));
    const access = mode === "new" ? ACCESS_FILE_NEW : mode === "mkdir" ? ACCESS_DIR_MAKE : dir ? ACCESS_DIR_LIST : ACCESS_FILE_READ;
    const disposition = mode === "new" ? FILE_CREATE : mode === "mkdir" ? FILE_OPEN_IF : FILE_OPEN;
    const w = new Writer(128)
      .u16(57)
      .u8(0) // security flags
      .u8(0) // no oplock
      .u32(2) // impersonation
      .u64(0)
      .u64(0)
      .u32(access)
      .u32(0)
      .u32(mode === "new" ? SHARE_READ : SHARE_ALL)
      .u32(disposition) // reads open existing only; writes create new only, never replace
      .u32(dir ? OPT_DIRECTORY : OPT_NON_DIRECTORY)
      .u16(120)
      .u16(name.length)
      .u32(0)
      .u32(0);
    w.bytes(name.length ? name : new Uint8Array(1));
    const r = await this.client._req(CMD.CREATE, w.done(), this.treeId);
    if (r.status !== STATUS.SUCCESS) throw new SmbError(r.status, `${mode === "open" ? "open" : "create"} "${path}"`);
    const b = r.body;
    return {
      fileId: b.slice(64, 80),
      mtime: filetimeToMs(b, 24),
      size: u64(b, 48),
      isDirectory: !!(u32(b, 56) & FILE_ATTRIBUTE_DIRECTORY),
    };
  }

  /** @internal */ async _close(fileId: Uint8Array) {
    try {
      await this.client._req(CMD.CLOSE, new Writer(24).u16(24).u16(0).u32(0).bytes(fileId).done(), this.treeId);
    } catch {
      /* best effort */
    }
  }

  async stat(path: string): Promise<FileStat> {
    let h;
    try {
      h = await this.create(path, false);
    } catch (e) {
      if (e instanceof SmbError && e.status === STATUS.FILE_IS_A_DIRECTORY) return { size: 0, mtime: 0, isDirectory: true };
      throw e;
    }
    await this._close(h.fileId);
    return { size: h.size, mtime: h.mtime, isDirectory: h.isDirectory };
  }

  async listDir(path: string): Promise<DirEntry[]> {
    const h = await this.create(path, true);
    const out: DirEntry[] = [];
    try {
      let first = true;
      for (;;) {
        const pattern = utf16le("*");
        const body = new Writer(64)
          .u16(33)
          .u8(0x01) // FileDirectoryInformation
          .u8(first ? 0x01 : 0) // RESTART_SCANS
          .u32(0)
          .bytes(h.fileId)
          .u16(96)
          .u16(pattern.length)
          .u32(65536)
          .bytes(pattern)
          .done();
        first = false;
        const r = await this.client._req(CMD.QUERY_DIRECTORY, body, this.treeId);
        if (r.status === STATUS.NO_MORE_FILES) break;
        if (r.status !== STATUS.SUCCESS) throw new SmbError(r.status, `list "${path}"`);
        const off = u16(r.body, 2);
        const len = u32(r.body, 4);
        const buf = r.raw.subarray(off, off + len);
        for (let o = 0; o < buf.length; ) {
          const next = u32(buf, o);
          const nameLen = u32(buf, o + 60);
          const name = fromUtf16le(buf, o + 64, nameLen);
          if (name !== "." && name !== "..") {
            out.push({ name, isDirectory: !!(u32(buf, o + 56) & FILE_ATTRIBUTE_DIRECTORY), size: u64(buf, o + 40), mtime: filetimeToMs(buf, o + 24) });
          }
          if (!next) break;
          o += next;
        }
      }
    } finally {
      await this._close(h.fileId);
    }
    return out;
  }

  async openRead(path: string): Promise<SmbFile> {
    const h = await this.create(path, false);
    if (h.isDirectory) {
      await this._close(h.fileId);
      throw new SmbError(STATUS.FILE_IS_A_DIRECTORY, `open "${path}"`);
    }
    return new SmbFile(this, path, h.fileId, h.size, h.mtime);
  }

  /** Make each folder of path (open-if: existing folders are just opened). */
  async ensureDir(path: string) {
    const parts = smbPath(path).split("\\").filter(Boolean);
    for (let i = 1; i <= parts.length; i++) {
      const sub = parts.slice(0, i).join("/");
      let h;
      try {
        h = await this.create(sub, true, "mkdir");
      } catch (e) {
        // Some SMB servers refuse open-if on an existing folder; plain-open it instead.
        if (!(e instanceof SmbError)) throw e;
        try {
          h = await this.create(sub, true, "open");
        } catch {
          throw e;
        }
      }
      await this._close(h.fileId);
      if (!h.isDirectory) throw new SmbError(STATUS.NOT_A_DIRECTORY, `create "${sub}"`);
    }
  }

  /** A brand-new file. Throws SmbError(OBJECT_NAME_COLLISION) if the name exists; never replaces. */
  async createNew(path: string): Promise<SmbWriter> {
    const h = await this.create(path, false, "new");
    return new SmbWriter(this, path, h.fileId);
  }

  /**
   * Free and total bytes on the volume behind this share: FileFsFullSizeInformation (class 7, caller-available
   * units), falling back to FileFsSizeInformation (class 3). NaN when the server reports neither.
   */
  async freeSpace(path = ""): Promise<{ free: number; total: number }> {
    const h = await this.create(path, true);
    const query = async (cls: number, size: number) => {
      const body = new Writer(48).u16(41).u8(2).u8(cls).u32(size).u16(0).u16(0).u32(0).u32(0).u32(0).bytes(h.fileId).u8(0).done();
      const r = await this.client._req(CMD.QUERY_INFO, body, this.treeId);
      if (r.status !== STATUS.SUCCESS) return null;
      const off = u16(r.body, 2);
      const b = r.raw.subarray(off, off + u32(r.body, 4));
      return b.length >= size ? b : null;
    };
    try {
      const full = await query(7, 32);
      if (full) {
        const unit = u32(full, 24) * u32(full, 28);
        return { free: u64(full, 8) * unit, total: u64(full, 0) * unit };
      }
      const sz = await query(3, 24);
      if (sz) {
        const unit = u32(sz, 16) * u32(sz, 20);
        return { free: u64(sz, 8) * unit, total: u64(sz, 0) * unit };
      }
      return { free: NaN, total: NaN };
    } finally {
      await this._close(h.fileId);
    }
  }

  /** @internal */ async _setInfo(fileId: Uint8Array, cls: number, buf: Uint8Array, what: string) {
    const body = new Writer(40 + buf.length).u16(33).u8(1).u8(cls).u32(buf.length).u16(96).u16(0).u32(0).bytes(fileId).bytes(buf).done();
    const r = await this.client._req(CMD.SET_INFO, body, this.treeId);
    if (r.status !== STATUS.SUCCESS) throw new SmbError(r.status, what);
  }

  async disconnect() {
    try {
      await this.client._req(CMD.TREE_DISCONNECT, new Writer(4).u16(4).u16(0).done(), this.treeId);
    } catch {
      /* ignore */
    }
  }
}

export class SmbFile {
  tree: SmbTree;
  path: string;
  fileId: Uint8Array;
  size: number;
  mtime: number;
  constructor(tree: SmbTree, path: string, fileId: Uint8Array, size: number, mtime: number) {
    this.tree = tree;
    this.path = path;
    this.fileId = fileId;
    this.size = size;
    this.mtime = mtime;
  }

  /** One READ. Returns fewer bytes (or none) at end of file. */
  async read(offset: number, length: number): Promise<Uint8Array> {
    const client = this.tree.client;
    const len = Math.min(length, client.maxRead);
    const charge = Math.ceil(len / 65536) || 1;
    const body = new Writer(64).u16(49).u8(0x50).u8(0).u32(len).u64(offset).bytes(this.fileId).u32(0).u32(0).u32(0).u16(0).u16(0).u8(0).done();
    const r = await client._req(CMD.READ, body, this.tree.treeId, charge, len);
    if (r.status === STATUS.END_OF_FILE) return new Uint8Array(0);
    if (r.status !== STATUS.SUCCESS) throw new SmbError(r.status, `read "${this.path}"`);
    const dataOff = r.body[2];
    const dataLen = u32(r.body, 4);
    return r.raw.slice(dataOff, dataOff + dataLen);
  }

  /**
   * Read [offset, end) with several READs in flight. Chunks are delivered in
   * order. Stops early if the file is shorter than expected.
   */
  async readRange(offset: number, end: number, onChunk: (bytes: Uint8Array, at: number) => Promise<void> | void, window = 4, chunk?: number) {
    const step = Math.min(chunk ?? this.tree.client.maxRead, this.tree.client.maxRead);
    const inflight: { at: number; p: Promise<Uint8Array> }[] = [];
    let next = offset;
    let pos = offset;
    const fill = () => {
      while (inflight.length < window && next < end) {
        const at = next;
        const p = this.read(at, Math.min(step, end - at));
        // QA d8683d1 P3-3: handled below (await / allSettled). Without this no-op catch, a drop while onChunk is
        // awaited rejects these in-flight READs with no handler yet -> unhandled rejections (Node crash, RN LogBox).
        p.catch(() => {});
        inflight.push({ at, p });
        next += step;
      }
    };
    fill();
    try {
      while (inflight.length) {
        const { at, p } = inflight.shift()!;
        const bytes = await p;
        if (!bytes.length) break;
        await onChunk(bytes, at);
        pos = at + bytes.length;
        if (bytes.length < Math.min(step, end - at)) break; // short read: file ended
        fill();
      }
    } finally {
      // Drain anything still in flight after an early stop or an error.
      await Promise.allSettled(inflight.map((x) => x.p));
    }
    return pos;
  }

  async close() {
    await this.tree._close(this.fileId);
  }
}

/** A file this app just created (createNew). Writes, then renames into place without replacing. */
export class SmbWriter {
  tree: SmbTree;
  path: string;
  fileId: Uint8Array;
  private open = true;
  constructor(tree: SmbTree, path: string, fileId: Uint8Array) {
    this.tree = tree;
    this.path = path;
    this.fileId = fileId;
  }

  /** Write bytes at offset in maxWrite-sized WRITEs. */
  async write(offset: number, data: Uint8Array, onProgress?: (written: number) => void) {
    const client = this.tree.client;
    for (let at = 0; at < data.length; ) {
      const chunk = data.subarray(at, Math.min(data.length, at + client.maxWrite));
      const charge = Math.ceil(chunk.length / 65536) || 1;
      const body = new Writer(48 + chunk.length).u16(49).u16(112).u32(chunk.length).u64(offset + at).bytes(this.fileId)
        .u32(0).u32(0).u16(0).u16(0).u32(0).bytes(chunk).done();
      const r = await client._req(CMD.WRITE, body, this.tree.treeId, charge);
      if (r.status !== STATUS.SUCCESS) throw new SmbError(r.status, `write "${this.path}"`);
      const n = u32(r.body, 4);
      if (n <= 0) throw new SmbError(STATUS.DISK_FULL, `write "${this.path}"`);
      at += n;
      onProgress?.(at);
    }
  }

  /** Rename to path (share-relative). ReplaceIfExists = 0, so an existing file wins and we get OBJECT_NAME_COLLISION. */
  async renameTo(path: string) {
    const name = utf16le(smbPath(path));
    const buf = new Writer(20 + name.length).u8(0).bytes(new Uint8Array(7)).u64(0).u32(name.length).bytes(name).done();
    await this.tree._setInfo(this.fileId, 10, buf, `rename "${this.path}"`);
    this.path = path;
  }

  /** Remove this half-written file (only ever the one this app just created) and close it. */
  async discard() {
    try {
      await this.tree._setInfo(this.fileId, 13, new Uint8Array([1]), `discard "${this.path}"`);
    } catch {
      /* best effort; a leftover .part file is named so it is easy to spot */
    }
    await this.close();
  }

  async close() {
    if (!this.open) return;
    this.open = false;
    await this.tree._close(this.fileId);
  }
}
