// Unit tests for the pure-TS ASIAIR layer (no network).
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash, createHmac } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { md4, md5, hmacMd5 } from "../src/asiair/smb/hash";
import { utf16le, fromUtf16le, u64, Writer, filetimeToMs, msToFiletime } from "../src/asiair/smb/bytes";
import { negotiateMessage, parseChallenge, authenticateMessage, spnegoInit, extractNtlm } from "../src/asiair/smb/ntlm";
import { parseFitsHeader, subMeta, expectedFitsSize } from "../src/asiair/fits";
import { isLightPath, parseAsiairName, nightOf } from "../src/asiair/names";
import { isAsiairSsid, subnetHosts } from "../src/asiair/discovery";
import { groupSubs, type RemoteSub } from "../src/asiair/listing";
import { MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";

const PUBLIC = new URL("../../backend/tests/data/public/", import.meta.url);

test("md4 matches RFC 1320 vectors", () => {
  const hex = (b: Uint8Array) => Buffer.from(b).toString("hex");
  assert.equal(hex(md4(new Uint8Array(0))), "31d6cfe0d16ae931b73c59d7e0c089c0");
  assert.equal(hex(md4(new TextEncoder().encode("abc"))), "a448017aaf21d8525fc10ae87aa6729d");
  assert.equal(hex(md4(new TextEncoder().encode("12345678901234567890123456789012345678901234567890123456789012345678901234567890"))), "e33b4ddc9c38f2199c3e7b164fcc0536");
});

test("md5 and hmac-md5 match node:crypto", () => {
  for (const s of ["", "a", "The quick brown fox", "x".repeat(200)]) {
    const b = new TextEncoder().encode(s);
    assert.equal(Buffer.from(md5(b)).toString("hex"), createHash("md5").update(b).digest("hex"));
    assert.equal(Buffer.from(hmacMd5(b, b)).toString("hex"), createHmac("md5", b).update(b).digest("hex"));
  }
});

test("byte helpers round-trip", () => {
  assert.equal(fromUtf16le(utf16le("EMMC Images")), "EMMC Images");
  const w = new Writer(4).u64(5_000_000_123).done();
  assert.equal(u64(w, 0), 5_000_000_123);
  const t = Date.UTC(2026, 10, 13, 22, 15, 1);
  assert.equal(filetimeToMs(msToFiletime(t), 0), t);
});

test("NTLM messages are well formed (guest NTLMv2 and anonymous)", () => {
  const n = negotiateMessage();
  assert.equal(Buffer.from(n.slice(0, 8)).toString("latin1"), "NTLMSSP\0");
  assert.ok(extractNtlm(spnegoInit(n)));
  // Fake challenge with target info containing a timestamp.
  const ti = new Writer().u16(7).u16(8).bytes(msToFiletime(Date.now())).u16(0).u16(0).done();
  const ch = new Writer().bytes(new TextEncoder().encode("NTLMSSP\0")).u32(2).u16(0).u16(0).u32(48).u32(0xe2898215).bytes(new Uint8Array(8).fill(7)).zeros(8).u16(ti.length).u16(ti.length).u32(48).bytes(ti).done();
  const parsed = parseChallenge(ch);
  assert.ok(parsed.timestamp);
  const guest = authenticateMessage(parsed, { kind: "user", user: "guest", password: "" });
  const ntLen = guest[20] | (guest[21] << 8);
  assert.equal(ntLen, 16 + 28 + ti.length + 4);
  const anon = authenticateMessage(parsed, { kind: "anonymous" });
  assert.equal(anon[20] | (anon[21] << 8), 0); // empty NT response
});

const PUBLIC_SAMPLE = fileURLToPath(new URL("M13_blue_0001.fits", PUBLIC));

test("FITS header parse on the public sample (first block only)", { skip: existsSync(PUBLIC_SAMPLE) ? false : "public sample FITS not downloaded" }, () => {
  const bytes = new Uint8Array(readFileSync(PUBLIC_SAMPLE));
  const h = parseFitsHeader(bytes.subarray(0, 2880 * 2));
  assert.ok(h.complete);
  const m = subMeta(h.cards);
  assert.equal(m.exptime, 5);
  assert.equal(m.dateObs, "2013-05-05T04:09:39");
  assert.equal(expectedFitsSize(h), bytes.length);
  const partial = parseFitsHeader(bytes.subarray(0, 160));
  assert.equal(partial.complete, false);
});

test("ASIAIR naming rules", () => {
  assert.ok(isLightPath("Autorun/Light/M42/Light_M42_120.0s_Bin1_2600MC_gain100_20261113-221501_-10.0C_0001.fit"));
  assert.ok(isLightPath("Plan/Light/M 31/Light_M 31_300.0s_Bin1_L_gain100_20261113-221501_-10.0C_0001.fits"));
  assert.ok(isLightPath("Autorun/Light/M42/Light_M42_0001.xisf"));
  assert.ok(isLightPath("Autorun/Light/M42/Light_M42_0001.tif"));
  assert.ok(isLightPath("Autorun/Light/M42/Light_M42_0001.tiff"));
  for (const p of ["Autorun/Dark/Dark_1.fit", "Autorun/Light/M42/Preview/x.fit", "Autorun/Light/M42/Stacked_M42.fit",
    "Autorun/Light/M42/master_light.fit", "Autorun/Light/M42/notes.txt", "Autorun/Flat/a.fits", "Autorun/Bias/b.fit", "Autorun/Light/M42/Light_x.jpg"]) {
    assert.equal(isLightPath(p), false, p);
  }
  const m = parseAsiairName("Light_M31_300.0s_Bin1_L_gain100_20261113-221501_-10.0C_0001.fit");
  assert.deepEqual([m.exptime, m.gain, m.filter, m.ccdTemp, m.bin], [300, 100, "L", -10, 1]);
  assert.equal(parseAsiairName("Light_M42_120.0s_Bin1_2600MC_gain100_20261113-221501_-10.0C_0001.fit").filter, undefined);
  assert.equal(parseAsiairName("Light_NGC7000_180.0s_Bin1_2600MM_Ha_gain100_20261113-221501_-10.0C_0001.fit").filter, "Ha");
  // 01:30 belongs to the previous evening's session.
  assert.equal(nightOf(new Date(2026, 10, 14, 1, 30).getTime()), "2026-11-13");
  assert.equal(nightOf(new Date(2026, 10, 13, 22, 0).getTime()), "2026-11-13");
});

test("SSID and subnet helpers", () => {
  assert.ok(isAsiairSsid("ASIAIR_7F2A"));
  assert.ok(!isAsiairSsid("HomeWiFi"));
  assert.ok(!isAsiairSsid(null));
  const hosts = subnetHosts("192.168.4.37");
  assert.equal(hosts.length, 253);
  assert.ok(!hosts.includes("192.168.4.37"));
});

test("grouping by target and night", () => {
  const mk = (target: string, t: number, size = 100): RemoteSub => ({ share: "EMMC Images", path: `Autorun/Light/${target}/${t}.fit`, name: `${t}.fit`, root: "Autorun/Light", target, size, mtime: t, capturedAt: t, night: nightOf(t), meta: { exptime: 60 } });
  const a = new Date(2026, 10, 13, 21).getTime();
  const g = groupSubs([mk("M42", a), mk("M42", a + 3600e3), mk("M42", a + 30 * 3600e3), mk("M31", a + 60e3)]);
  assert.equal(g.length, 3);
  const m42 = g.find((x) => x.target === "M42" && x.night === "2026-11-13")!;
  assert.equal(m42.count, 2);
  assert.equal(m42.exposureSec, 120);
  assert.equal(m42.bytes, 200);
});

test("upload queue: offline keeps items, 403 join then retry, 409 is terminal, backoff", async () => {
  let now = 1000;
  let online = false;
  const joined = new Set<string>();
  const calls: string[] = [];
  const q = new UploadQueue(new MemoryQueueStore(), async (item) => {
    calls.push(item.filename);
    if (!online) throw new TypeError("fetch failed");
    if (item.filename === "left.fit") return { status: 409, body: { detail: "you left this party; rejoin to add subs" } };
    if (item.filename === "busy.fit" && calls.filter((c) => c === "busy.fit").length < 3) return { status: 503, body: {} };
    if (!joined.has(item.stackId)) return { status: 403, body: { detail: "join this stack first" } };
    return { status: 200, body: { sub: { id: "s" + calls.length, status: "accepted" } } };
  }, { now: () => now, baseDelayMs: 1000, join: async (id) => { joined.add(id); } });
  await q.init();
  for (const f of ["a.fit", "b.fit", "left.fit", "busy.fit"]) await q.enqueue({ sourceKey: f, localPath: "/x/" + f, filename: f, stackId: "abc123" });
  await q.enqueue({ sourceKey: "a.fit", localPath: "/x/a.fit", filename: "a.fit", stackId: "abc123" }); // dedupe
  assert.equal(q.items.length, 4);
  let r = await q.pump();
  assert.ok(r.offline);
  assert.equal(q.stats().queued, 4);
  assert.equal(calls.length, 1, "stops at the first offline failure");
  online = true;
  r = await q.pump(); // a.fit is backing off, the rest go
  assert.equal(q.items.find((i) => i.filename === "b.fit")!.state, "done");
  assert.equal(q.items.find((i) => i.filename === "left.fit")!.state, "failed");
  assert.equal(q.items.find((i) => i.filename === "busy.fit")!.state, "queued");
  now += 10_000;
  r = await q.pump();
  now += 10_000;
  r = await q.pump();
  assert.deepEqual(q.stats(), { queued: 0, uploading: 0, done: 3, failed: 1 });
  assert.ok(joined.has("abc123"));
});
