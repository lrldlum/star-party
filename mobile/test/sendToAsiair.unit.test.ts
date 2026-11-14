// Send to ASIAIR against a mocked SMB share: write, name collision (auto-suffix, never overwrite),
// no space, disconnected, wrong network / wrong ASIAIR, storage missing, and the temp file cleanup.
import { test } from "node:test";
import assert from "node:assert/strict";

import { SmbError, SmbLinkError, STATUS } from "../src/asiair/smb/client";
import { asiairFolder, masterName, safeSegment, sendToAsiair, SendError, type SendEnv, type SendProgress, type WritableShare, type WriteHandle } from "../src/asiair/sendToAsiair";

class MockShare implements WritableShare {
  files = new Map<string, Uint8Array>();
  dirs = new Set<string>();
  free: number;
  dropAfter = Infinity; // bytes written before the link drops
  fullAfter = Infinity; // bytes written before DISK_FULL
  written = 0;
  constructor(free = 1 << 30, existing: Record<string, string> = {}) {
    this.free = free;
    for (const [k, v] of Object.entries(existing)) this.files.set(k, new TextEncoder().encode(v));
  }
  async ensureDir(path: string) {
    const parts = path.split("/");
    for (let i = 1; i <= parts.length; i++) this.dirs.add(parts.slice(0, i).join("/"));
  }
  async freeSpace() {
    return { free: this.free, total: 64 << 30 };
  }
  async createNew(path: string): Promise<WriteHandle> {
    if (this.files.has(path)) throw new SmbError(STATUS.OBJECT_NAME_COLLISION, `create "${path}"`);
    const dir = path.split("/").slice(0, -1).join("/");
    if (!this.dirs.has(dir)) throw new SmbError(STATUS.OBJECT_PATH_NOT_FOUND, `create "${path}"`);
    this.files.set(path, new Uint8Array(0));
    let cur = path;
    const share = this;
    return {
      async write(offset, data, onProgress) {
        for (let at = 0; at < data.length; at += 4096) {
          const n = Math.min(4096, data.length - at);
          if (share.written + n > share.dropAfter) throw new SmbLinkError("socket closed");
          if (share.written + n > share.fullAfter) throw new SmbError(STATUS.DISK_FULL, `write "${cur}"`);
          share.written += n;
          const old = share.files.get(cur)!;
          const next = new Uint8Array(Math.max(old.length, offset + at + n));
          next.set(old);
          next.set(data.subarray(at, at + n), offset + at);
          share.files.set(cur, next);
          onProgress?.(at + n);
        }
      },
      async renameTo(to) {
        if (share.files.has(to)) throw new SmbError(STATUS.OBJECT_NAME_COLLISION, `rename "${cur}"`);
        share.files.set(to, share.files.get(cur)!);
        share.files.delete(cur);
        cur = to;
      },
      async discard() {
        share.files.delete(cur);
      },
      async close() {},
    };
  }
}

function env(share: MockShare | null, over: Partial<SendEnv> = {}, shares = ["EMMC Images"]): SendEnv & { progress: SendProgress[] } {
  const progress: SendProgress[] = [];
  return {
    onAsiairNetwork: async () => true,
    pairedHost: "10.0.0.1",
    storage: "emmc",
    connection: {
      host: "10.0.0.1",
      async withTree(name, fn) {
        if (!share || !shares.includes(name)) throw new SmbError(STATUS.BAD_NETWORK_NAME, `tree "${name}"`);
        return fn(share);
      },
    },
    onProgress: (p) => progress.push(p),
    progress,
    ...over,
  };
}

const data = (n: number, seed = 7) => Uint8Array.from({ length: n }, (_, i) => (i * seed) & 255);
const item = (filter: string, n = 20000) => ({ party: "Dark Sky Friday", target: "M42 Orion", filter, date: "2026-11-14", data: data(n) });

test("names and folders follow the ASIAIR layout", () => {
  assert.equal(asiairFolder("Dark Sky Friday", "M42 Orion"), "StarParty/Dark_Sky_Friday/M42_Orion");
  assert.equal(masterName("M42 Orion", "Ha", "2026-11-14"), "M42_Orion_Ha_masters_20261114.fits");
  assert.equal(masterName("M42", "SHO", new Date(2026, 10, 14), "fits", 3), "M42_SHO_masters_20261114_3.fits");
  assert.equal(safeSegment("../../etc"), "etc");
  assert.equal(safeSegment("Nébuleuse d'Orion"), "Nebuleuse_d_Orion");
});

test("writes the master into StarParty/<party>/<target>/ with progress", async () => {
  const s = new MockShare();
  const e = env(s);
  const [f] = await sendToAsiair([item("Ha")], e);
  assert.equal(f.path, "StarParty/Dark_Sky_Friday/M42_Orion/M42_Orion_Ha_masters_20261114.fits");
  assert.equal(f.share, "EMMC Images");
  assert.equal(f.suffixed, false);
  assert.deepEqual(s.files.get(f.path), data(20000));
  assert.equal([...s.files.keys()].filter((k) => k.endsWith(".part")).length, 0);
  assert.equal(e.progress[0].phase, "checking");
  assert.ok(e.progress.some((p) => p.phase === "writing" && p.written < p.total));
  assert.deepEqual(e.progress.at(-1), { item: 0, items: 1, name: "M42_Orion_Ha_masters_20261114.fits", written: 20000, total: 20000, phase: "done" });
});

test("a name collision gets an auto-suffix and never overwrites", async () => {
  const dir = "StarParty/Dark_Sky_Friday/M42_Orion";
  const s = new MockShare(1 << 30, { [`${dir}/M42_Orion_Ha_masters_20261114.fits`]: "theirs", [`${dir}/M42_Orion_Ha_masters_20261114_2.fits`]: "theirs too" });
  await s.ensureDir(dir);
  const [f] = await sendToAsiair([item("Ha")], env(s));
  assert.equal(f.name, "M42_Orion_Ha_masters_20261114_3.fits");
  assert.equal(f.suffixed, true);
  assert.equal(new TextDecoder().decode(s.files.get(`${dir}/M42_Orion_Ha_masters_20261114.fits`)), "theirs");
  assert.equal(new TextDecoder().decode(s.files.get(`${dir}/M42_Orion_Ha_masters_20261114_2.fits`)), "theirs too");
  // Sending the same thing again makes _4, not a replacement.
  const [g] = await sendToAsiair([item("Ha")], env(s));
  assert.equal(g.name, "M42_Orion_Ha_masters_20261114_4.fits");
});

test("download all sends every master in one go", async () => {
  const s = new MockShare();
  const out = await sendToAsiair([item("Ha"), item("OIII"), item("SHO", 30000)], env(s));
  assert.deepEqual(out.map((f) => f.name), ["M42_Orion_Ha_masters_20261114.fits", "M42_Orion_OIII_masters_20261114.fits", "M42_Orion_SHO_masters_20261114.fits"]);
});

test("not enough free space: refuses before writing anything", async () => {
  const s = new MockShare(5 * 1024 * 1024);
  await assert.rejects(sendToAsiair([item("Ha")], env(s)), (e: SendError) => e.kind === "no_space" && /needs .* free\. Nothing was written/.test(e.message));
  assert.equal(s.files.size, 0);
});

test("free space that can't be read fails closed", async () => {
  const s = new MockShare(NaN);
  await assert.rejects(sendToAsiair([item("Ha")], env(s)), (e: SendError) => e.kind === "no_space" && /Couldn't read the free space/.test(e.message));
  assert.equal(s.files.size, 0);
});

test("disk fills up mid-copy: the temp file is removed, nothing else touched", async () => {
  const s = new MockShare(1 << 30, { "StarParty/keep.txt": "x" });
  s.fullAfter = 10000;
  await assert.rejects(sendToAsiair([item("Ha")], env(s)), (e: SendError) => e.kind === "no_space");
  assert.deepEqual([...s.files.keys()], ["StarParty/keep.txt"]);
});

test("disconnected mid-copy reports a clear error and leaves no partial master", async () => {
  const s = new MockShare();
  s.dropAfter = 8192;
  await assert.rejects(sendToAsiair([item("Ha")], env(s)), (e: SendError) => e.kind === "disconnected" && /still on its Wi-Fi/.test(e.message));
  assert.equal([...s.files.keys()].filter((k) => k.endsWith(".fits")).length, 0);
});

test("needs the ASIAIR's network and only the member's own ASIAIR", async () => {
  const s = new MockShare();
  await assert.rejects(sendToAsiair([item("Ha")], env(s, { onAsiairNetwork: async () => false })), (e: SendError) => e.kind === "not_on_network");
  await assert.rejects(sendToAsiair([item("Ha")], env(s, { pairedHost: "192.168.1.40" })), (e: SendError) => e.kind === "not_your_asiair");
  await assert.rejects(sendToAsiair([item("Ha")], env(s, { pairedHost: null })), (e: SendError) => e.kind === "not_your_asiair");
  assert.equal(s.files.size, 0);
});

test("USB/SD storage uses the Udisk share; a missing drive says so", async () => {
  const s = new MockShare();
  const [f] = await sendToAsiair([item("Ha")], env(s, { storage: "usb" }, ["Udisk Images"]));
  assert.equal(f.share, "Udisk Images");
  await assert.rejects(sendToAsiair([item("Ha")], env(s, { storage: "usb" }, ["EMMC Images"])), (e: SendError) => e.kind === "no_storage");
  // eMMC falls back across the share names older firmware uses.
  const [g] = await sendToAsiair([item("OIII")], env(s, {}, ["Images"]));
  assert.equal(g.share, "Images");
});

test("cancel stops the copy and cleans up", async () => {
  const s = new MockShare();
  const signal = { aborted: false };
  const e = env(s, { signal, onProgress: (p) => { if (p.written > 4000) signal.aborted = true; } });
  await assert.rejects(sendToAsiair([item("Ha")], e), (x: SendError) => /Cancelled/.test(x.message));
  assert.equal([...s.files.keys()].length, 0);
});
