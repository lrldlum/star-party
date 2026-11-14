// Little-endian byte helpers with no Node Buffer dependency, so the same code
// runs in Node (tests) and in React Native (Hermes).

export function concat(parts: Uint8Array[]): Uint8Array {
  let n = 0;
  for (const p of parts) n += p.length;
  const out = new Uint8Array(n);
  let o = 0;
  for (const p of parts) {
    out.set(p, o);
    o += p.length;
  }
  return out;
}

export function u16(b: Uint8Array, o: number): number {
  return b[o] | (b[o + 1] << 8);
}

export function u32(b: Uint8Array, o: number): number {
  return (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16)) + b[o + 3] * 0x1000000;
}

/** Unsigned 64-bit as a JS number. Exact below 2^53, which covers file sizes. */
export function u64(b: Uint8Array, o: number): number {
  return u32(b, o) + u32(b, o + 4) * 0x100000000;
}

export function utf16le(s: string): Uint8Array {
  const out = new Uint8Array(s.length * 2);
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    out[i * 2] = c & 0xff;
    out[i * 2 + 1] = c >> 8;
  }
  return out;
}

export function fromUtf16le(b: Uint8Array, o = 0, len = b.length - o): string {
  let s = "";
  for (let i = 0; i + 1 < len; i += 2) s += String.fromCharCode(b[o + i] | (b[o + i + 1] << 8));
  return s;
}

export function ascii(s: string): Uint8Array {
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i) & 0xff;
  return out;
}

export function fromAscii(b: Uint8Array, o = 0, len = b.length - o): string {
  let s = "";
  for (let i = 0; i < len; i++) s += String.fromCharCode(b[o + i]);
  return s;
}

export function randomBytes(n: number): Uint8Array {
  const out = new Uint8Array(n);
  const c = (globalThis as any).crypto;
  if (c && typeof c.getRandomValues === "function") {
    c.getRandomValues(out);
  } else {
    for (let i = 0; i < n; i++) out[i] = Math.floor(Math.random() * 256);
  }
  return out;
}

/** FILETIME (100 ns ticks since 1601) to Unix milliseconds. */
export function filetimeToMs(b: Uint8Array, o: number): number {
  const ticks = u64(b, o);
  if (ticks === 0) return 0;
  return Math.round(ticks / 10000 - 11644473600000);
}

export function msToFiletime(ms: number): Uint8Array {
  const ticks = BigInt(Math.round(ms)) * 10000n + 116444736000000000n;
  const out = new Uint8Array(8);
  let t = ticks;
  for (let i = 0; i < 8; i++) {
    out[i] = Number(t & 0xffn);
    t >>= 8n;
  }
  return out;
}

/** Growable little-endian writer. */
export class Writer {
  buf: Uint8Array;
  pos: number;
  constructor(size = 256) {
    this.buf = new Uint8Array(size);
    this.pos = 0;
  }
  private ensure(n: number) {
    if (this.pos + n <= this.buf.length) return;
    let size = this.buf.length * 2;
    while (size < this.pos + n) size *= 2;
    const next = new Uint8Array(size);
    next.set(this.buf);
    this.buf = next;
  }
  u8(v: number) {
    this.ensure(1);
    this.buf[this.pos++] = v & 0xff;
    return this;
  }
  u16(v: number) {
    this.ensure(2);
    this.buf[this.pos++] = v & 0xff;
    this.buf[this.pos++] = (v >>> 8) & 0xff;
    return this;
  }
  u32(v: number) {
    this.ensure(4);
    this.buf[this.pos++] = v & 0xff;
    this.buf[this.pos++] = (v >>> 8) & 0xff;
    this.buf[this.pos++] = (v >>> 16) & 0xff;
    this.buf[this.pos++] = (v >>> 24) & 0xff;
    return this;
  }
  u64(v: number) {
    const lo = v % 0x100000000;
    const hi = Math.floor(v / 0x100000000);
    return this.u32(lo).u32(hi);
  }
  bytes(b: Uint8Array) {
    this.ensure(b.length);
    this.buf.set(b, this.pos);
    this.pos += b.length;
    return this;
  }
  zeros(n: number) {
    this.ensure(n);
    this.buf.fill(0, this.pos, this.pos + n);
    this.pos += n;
    return this;
  }
  align(n: number) {
    while (this.pos % n) this.u8(0);
    return this;
  }
  /** Overwrite a u16/u32 at an earlier position (for offsets known later). */
  setU16(at: number, v: number) {
    this.buf[at] = v & 0xff;
    this.buf[at + 1] = (v >>> 8) & 0xff;
  }
  setU32(at: number, v: number) {
    this.setU16(at, v & 0xffff);
    this.setU16(at + 2, (v >>> 16) & 0xffff);
  }
  done(): Uint8Array {
    return this.buf.slice(0, this.pos);
  }
}
