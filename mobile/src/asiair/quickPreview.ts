// QA ec77050 P2-1: a reduced first look while the first full light is still crossing a slow ASIAIR link.
// Read the header, then every k-th 2x2 Bayer block (two whole rows per kept row pair, every k-th column pair kept),
// and build a small FITS with the same header (NAXIS1/NAXIS2 rewritten): same Bayer pattern, about 1/k of the bytes
// read and 1/k^2 of the pixels sent. The server shows it until the first real Live view and never stacks it.
import { FITS_BLOCK, parseFitsHeader } from "./fits";

export type ReadAt = (offset: number, length: number) => Promise<Uint8Array>;

function card(key: string, value: number): string {
  return (key.padEnd(8) + "= " + String(value).padStart(20)).padEnd(80);
}

async function readFull(read: ReadAt, offset: number, length: number): Promise<Uint8Array> {
  const out = new Uint8Array(length);
  let have = 0;
  while (have < length) {
    const b = await read(offset + have, length - have);
    if (!b.length) throw new Error("file shorter than its header says");
    out.set(b, have);
    have += b.length;
  }
  return out;
}

export async function reducedFits(read: ReadAt, o: { k?: number; window?: number; stopped?: () => boolean } = {}): Promise<Uint8Array | null> {
  const k = o.k ?? 8;
  let head = new Uint8Array(0);
  let h = parseFitsHeader(head);
  for (let b = 0; b < 8 && !h.complete; b++) {
    const chunk = await readFull(read, b * FITS_BLOCK, FITS_BLOCK);
    const next = new Uint8Array(head.length + chunk.length);
    next.set(head);
    next.set(chunk, head.length);
    head = next;
    h = parseFitsHeader(head);
  }
  const W = Number(h.cards.NAXIS1), H = Number(h.cards.NAXIS2), bpp = Math.abs(Number(h.cards.BITPIX)) / 8;
  if (!h.complete || Number(h.cards.NAXIS) !== 2 || !(W > 1 && H > 1 && bpp >= 1)) return null; // only 2-D mosaics
  const rowBytes = W * bpp;
  const rows: number[] = [];
  for (let r = 0; r + 1 < H; r += 2 * k) rows.push(r);
  const cols: number[] = [];
  for (let c = 0; c + 1 < W; c += 2 * k) cols.push(c);
  const outW = cols.length * 2, outH = rows.length * 2;
  const data = new Uint8Array(Math.ceil((outW * outH * bpp) / FITS_BLOCK) * FITS_BLOCK);
  let next = 0;
  const worker = async () => {
    while (next < rows.length) {
      if (o.stopped?.()) throw new Error("stopped");
      const i = next++;
      const pair = await readFull(read, h.headerBytes + rows[i] * rowBytes, 2 * rowBytes);
      for (let dr = 0; dr < 2; dr++) {
        const dst = (i * 2 + dr) * outW * bpp;
        cols.forEach((c, j) => data.set(pair.subarray(dr * rowBytes + c * bpp, dr * rowBytes + (c + 2) * bpp), dst + j * 2 * bpp));
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(o.window ?? 4, rows.length) }, worker));
  const hdr = head.slice(0, h.headerBytes);
  const enc = (s: string) => Uint8Array.from(s, (ch) => ch.charCodeAt(0));
  for (let i = 0; i * 80 < hdr.length; i++) {
    const key = String.fromCharCode(...hdr.subarray(i * 80, i * 80 + 8)).trim();
    if (key === "NAXIS1") hdr.set(enc(card("NAXIS1", outW)), i * 80);
    if (key === "NAXIS2") hdr.set(enc(card("NAXIS2", outH)), i * 80);
    if (key === "END") break;
  }
  const out = new Uint8Array(hdr.length + data.length);
  out.set(hdr);
  out.set(data, hdr.length);
  return out;
}

type Openable = { read: ReadAt; close: () => Promise<void> };

/** A flaky link drops or stalls the SMB session: reopen the file once for all in-flight reads and re-read only the
 * failed range at the same offset (at most `maxRetries` failed reads in all). Read-only: nothing is ever written.
 * QA 44e5528 bug 3: on a starved link the reopen came right after the connection dropped, while it was still
 * reconnecting; the open() error was swallowed (`.catch(() => null)`) and every later read failed with "ASIAIR file
 * not open" until the budget ran out. Now a failed open waits for the reconnect (`reconnect`, e.g. the connection's
 * smb()) and is retried with growing pauses (pauseMs, 2x, ... up to maxPauseMs, `openTries` times per reopen), and
 * when it still fails the real error is what the caller sees. */
export function retryingReader(open: () => Promise<Openable>, stopped: () => boolean, maxRetries = 6, pauseMs = 1000,
                               o: { maxPauseMs?: number; openTries?: number; reconnect?: () => Promise<unknown> } = {}) {
  const maxPause = o.maxPauseMs ?? 8000;
  const openTries = o.openTries ?? 6;
  let f: Openable | null = null;
  let started = false;
  let opening: Promise<void> | null = null;
  let lastErr: unknown = null;
  let retries = 0;
  let opens = 0;
  const sleep = (ms: number) => new Promise((ok) => setTimeout(ok, ms));
  /** (Re)open: close the broken handle, then try until it opens, the reader is stopped or openTries ran out. */
  const reopen = (broken: Openable | null, initial: boolean) => {
    opening ??= (async () => {
      if (broken) await broken.close().catch(() => {});
      for (let k = 0; k < openTries; k++) {
        if (!initial || k > 0) await sleep(Math.min(maxPause, pauseMs * 2 ** Math.max(0, initial ? k - 1 : k)));
        if (stopped()) return;
        if (!initial || k > 0) await o.reconnect?.().catch((e) => { lastErr = e; });
        try {
          f = await open();
          opens++;
          return;
        } catch (e) {
          f = null;
          lastErr = e;
        }
      }
    })().finally(() => { opening = null; });
    return opening;
  };
  const read: ReadAt = async (off, len) => {
    if (!started) { started = true; await reopen(null, true); }
    for (;;) {
      if (opening) await opening;
      const mine = f;
      try {
        if (!mine) throw (lastErr ?? new Error("ASIAIR file not open"));
        return await mine.read(off, len);
      } catch (e) {
        if (mine) lastErr = e;
        if (stopped() || ++retries > maxRetries) throw e;
        if (f === mine) { f = null; await reopen(mine, false); }
      }
    }
  };
  return { read, retries: () => retries, opens: () => opens, close: async () => { if (opening) await opening.catch(() => {}); await f?.close().catch(() => {}); } };
}
