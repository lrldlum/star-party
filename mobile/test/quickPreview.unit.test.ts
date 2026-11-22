import test from "node:test";
import assert from "node:assert/strict";
import { reducedFits, retryingReader } from "../src/asiair/quickPreview";
import { parseFitsHeader } from "../src/asiair/fits";

function fits(W: number, H: number): Uint8Array {
  const cards = ["SIMPLE  =                    T", "BITPIX  =                   16", "NAXIS   =                    2",
    `NAXIS1  = ${String(W).padStart(20)}`, `NAXIS2  = ${String(H).padStart(20)}`, "BZERO   =                32768",
    "BAYERPAT= 'RGGB    '", "END"].map((c) => c.padEnd(80)).join("");
  const head = new Uint8Array(2880).fill(32);
  head.set(Uint8Array.from(cards, (c) => c.charCodeAt(0)));
  const data = new Uint8Array(Math.ceil((W * H * 2) / 2880) * 2880);
  for (let r = 0; r < H; r++) for (let c = 0; c < W; c++) { data[(r * W + c) * 2] = r; data[(r * W + c) * 2 + 1] = c; }
  const out = new Uint8Array(head.length + data.length);
  out.set(head); out.set(data, head.length);
  return out;
}

test("quick preview: every k-th Bayer 2x2 block, header kept with the new size, ~1/k of the file read", async () => {
  const W = 64, H = 48, src = fits(W, H);
  let readBytes = 0;
  const read = async (off: number, len: number) => { const b = src.slice(off, Math.min(off + len, off + 1000, src.length)); readBytes += b.length; return b; };
  const out = (await reducedFits(read, { k: 4 }))!;
  const h = parseFitsHeader(out);
  assert.equal(h.cards.NAXIS1, 16); assert.equal(h.cards.NAXIS2, 12);
  assert.equal(h.cards.BAYERPAT, "RGGB"); assert.equal(h.cards.BZERO, 32768);
  assert.equal(out.length % 2880, 0);
  const px = (r: number, c: number) => [out[h.headerBytes + (r * 16 + c) * 2], out[h.headerBytes + (r * 16 + c) * 2 + 1]];
  assert.deepEqual(px(0, 0), [0, 0]); assert.deepEqual(px(0, 1), [0, 1]); assert.deepEqual(px(1, 1), [1, 1]);
  assert.deepEqual(px(2, 2), [8, 8]); assert.deepEqual(px(3, 3), [9, 9]); // block 1 = source rows 8-9, cols 8-9 (k=4)
  assert.ok(readBytes < 2880 + (W * H * 2) / 4 + 1, `read ${readBytes}`);
});

test("quick preview: not a 2-D mosaic (an RGB cube) -> nothing to send", async () => {
  const src = fits(8, 8);
  const s = String.fromCharCode(...src.subarray(0, 2880)).replace("NAXIS   =                    2", "NAXIS   =                    3");
  src.set(Uint8Array.from(s, (c) => c.charCodeAt(0)));
  assert.equal(await reducedFits(async (o, l) => src.slice(o, o + l)), null);
});

test("quick preview on a flaky link: a dropped session is reopened once for all reads, failed rows re-read, same result", async () => {
  const W = 64, H = 48, src = fits(W, H);
  const clean = (await reducedFits(async (o, l) => src.slice(o, o + l), { k: 4 }))!;
  let opens = 0, calls = 0;
  const open = async () => {
    const gen = ++opens;
    return { read: async (o: number, l: number) => {
      calls++;
      if (gen === 1 && calls > 3) throw new Error("SMB request 8 timed out (nothing received for 31 s)"); // session dies
      return src.slice(o, o + l);
    }, close: async () => {} };
  };
  const rr = retryingReader(open, () => false, 6, 1);
  const out = (await reducedFits(rr.read, { k: 4, window: 4 }))!;
  assert.deepEqual(out, clean);
  assert.equal(opens, 2); // one reopen shared by the in-flight reads
  assert.ok(rr.retries() >= 1 && rr.retries() <= 4);
});

test("quick preview: gives up after the retry budget (the full copy then goes ahead)", async () => {
  const rr = retryingReader(async () => ({ read: async () => { throw new Error("link down"); }, close: async () => {} }), () => false, 2, 1);
  await assert.rejects(reducedFits(rr.read), /link down/);
  assert.equal(rr.retries(), 3);
});
