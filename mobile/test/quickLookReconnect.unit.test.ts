// QA 44e5528 bug 3: on a starved SMB link the late quick look failed "ASIAIR file not open" x8: retryingReader reopened
// the file 1 s after the connection dropped, while it was still reconnecting, swallowed the open() error and burnt its
// budget. Mock ASIAIR connection: drops mid-read, takes 20 s to reconnect (open() fails with a link error meanwhile).
// Read-only: the mock has no write at all.
import { mock, test } from "node:test";
import assert from "node:assert/strict";
import { reducedFits, retryingReader } from "../src/asiair/quickPreview";
import { SmbLinkError } from "../src/asiair/smb/client";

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

/** A fake ASIAIR SMB connection (read-only): the session drops after `dropAfterReads` reads and is back `reconnectMs` later. */
function flakyAsiair(src: Uint8Array, o: { dropAfterReads: number; reconnectMs: number; neverBack?: boolean }) {
  const st = { up: true, reads: 0, opens: 0, openFails: 0, offsets: [] as number[], failedOffsets: [] as number[], session: 1, reconnects: 0 };
  let backAt = 0;
  const drop = () => { st.up = false; backAt = Date.now() + o.reconnectMs; };
  const smb = async () => { // like AsiairConnection.smb(): reconnects once the link is back
    if (st.up) return;
    if (o.neverBack || Date.now() < backAt) throw new SmbLinkError("SMB connection lost: ECONNREFUSED");
    st.up = true; st.session++; st.reconnects++;
  };
  const open = async () => {
    await smb();
    st.opens++;
    const session = st.session;
    return {
      read: async (off: number, len: number) => {
        if (!st.up || session !== st.session) { st.failedOffsets.push(off); throw new SmbLinkError("SMB connection lost: closed"); }
        if (++st.reads === o.dropAfterReads) { drop(); st.failedOffsets.push(off); throw new SmbLinkError("SMB connection lost: ECONNRESET"); }
        st.offsets.push(off);
        return src.slice(off, Math.min(off + len, src.length));
      },
      close: async () => {},
    };
  };
  const openCounted = async () => { try { return await open(); } catch (e) { st.openFails++; throw e; } };
  return { st, open: openCounted, reconnect: smb };
}

async function runWithTimers<T>(p: Promise<T>, maxSec: number) {
  let done = false;
  void p.then(() => { done = true; }, () => { done = true; });
  for (let i = 0; i < maxSec * 10 && !done; i++) {
    mock.timers.tick(100);
    for (let k = 0; k < 10; k++) await new Promise<void>((ok) => setImmediate(ok));
  }
  return p;
}

test("bug 3: a drop mid-read with a 20 s reconnect: the file is re-opened after the reconnect and reading resumes at the failed offset", async () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  try {
    const W = 64, H = 48, src = fits(W, H);
    const clean = (await reducedFits(async (o, l) => src.slice(o, o + l), { k: 4 }))!;
    const a = flakyAsiair(src, { dropAfterReads: 5, reconnectMs: 20_000 });
    const rr = retryingReader(a.open, () => false, 6, 1000, { reconnect: a.reconnect });
    const out = await runWithTimers(reducedFits(rr.read, { k: 4, window: 1 }), 120);
    assert.deepEqual(out, clean, "same quick look as on a clean link");
    assert.equal(a.st.reconnects, 1);
    assert.equal(a.st.opens, 2, "opened once, re-opened once after the reconnect");
    assert.ok(a.st.openFails >= 1, "opens during the reconnect failed (and were retried, not swallowed)");
    assert.equal(a.st.failedOffsets.length, 1);
    assert.equal(a.st.offsets.filter((x) => x === a.st.failedOffsets[0]).length, 1, "the failed range was re-read once at its offset");
    assert.equal(rr.retries(), 1, "one failed read, not a budget burnt on 'file not open'");
  } finally { mock.timers.reset(); }
});

test("bug 3: the old 1 s / 6-try reopen could not outlast a 20 s reconnect (regression guard on the timing)", async () => {
  // With openTries 1 and no growth (the old behaviour) the reader gives up before the link is back.
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  try {
    const src = fits(64, 48);
    const a = flakyAsiair(src, { dropAfterReads: 5, reconnectMs: 20_000 });
    const rr = retryingReader(a.open, () => false, 6, 1000, { openTries: 1, maxPauseMs: 1000 });
    await assert.rejects(runWithTimers(reducedFits(rr.read, { k: 4, window: 1 }), 120), /SMB connection lost/);
  } finally { mock.timers.reset(); }
});

test("bug 3: a link that never comes back: the real open error is reported (not 'ASIAIR file not open'), and it stops", async () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  try {
    const src = fits(64, 48);
    const a = flakyAsiair(src, { dropAfterReads: 3, reconnectMs: 0, neverBack: true });
    const rr = retryingReader(a.open, () => false, 2, 1000, { reconnect: a.reconnect });
    await assert.rejects(runWithTimers(reducedFits(rr.read, { k: 4, window: 1 }), 600), (e: Error) => {
      assert.match(e.message, /SMB connection lost: ECONNREFUSED/);
      assert.doesNotMatch(e.message, /file not open/);
      return true;
    });
  } finally { mock.timers.reset(); }
});

test("bug 3: stopped() (the 90 s cap / Cancel) ends the reopen loop at once", async () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  try {
    const src = fits(64, 48);
    const a = flakyAsiair(src, { dropAfterReads: 3, reconnectMs: 0, neverBack: true });
    let stop = false;
    setTimeout(() => { stop = true; }, 5000);
    const rr = retryingReader(a.open, () => stop, 6, 1000, { reconnect: a.reconnect });
    await assert.rejects(runWithTimers(reducedFits(rr.read, { k: 4, window: 1 }), 60));
    assert.ok(Date.now() < 15_000, `stopped at ${Date.now()} ms`);
  } finally { mock.timers.reset(); }
});
