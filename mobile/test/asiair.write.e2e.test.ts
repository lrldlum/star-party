// Send to ASIAIR over a real SMB2 wire: the app's pure-TS client against a writable SMB server
// (scripts/smb_write_sim.py, impacket). Checks create-new, multi-chunk WRITE, rename-without-replace,
// auto-suffix and that existing files are never touched. Skips when no impacket Python is available.
//   SMB_WRITE_PY=/path/to/python-with-impacket npx tsx --test test/asiair.write.e2e.test.ts
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { AsiairConnection } from "../src/asiair/connection";
import { nodeConnector } from "../src/asiair/smb/transport-node";
import { sendToAsiair, type SendEnv } from "../src/asiair/sendToAsiair";

const REPO = fileURLToPath(new URL("../../", import.meta.url));
const PY = process.env.SMB_WRITE_PY ?? "/tmp/smbvenv/bin/python";
const PORT = Number(process.env.SMB_WRITE_PORT ?? 4466);
const haveImpacket = existsSync(PY) && spawnSync(PY, ["-c", "import impacket.smbserver"]).status === 0;
const root = mkdtempSync(join(tmpdir(), "asiair-write-"));
let server: ChildProcess | null = null;
let conn: AsiairConnection;
const sha = (b: Uint8Array) => createHash("sha256").update(b).digest("hex");

before(async () => {
  if (!haveImpacket) return;
  server = spawn(PY, [join(REPO, "scripts/smb_write_sim.py"), String(PORT), root], { stdio: "ignore" });
  for (let i = 0; i < 50; i++) {
    try {
      conn = new AsiairConnection(nodeConnector, "127.0.0.1", PORT, {});
      await conn.tree("EMMC Images");
      return;
    } catch {
      await new Promise((r) => setTimeout(r, 100));
    }
  }
  throw new Error("SMB write sim did not start");
});
after(async () => {
  await conn?.close().catch(() => {});
  server?.kill();
});

const env = (): SendEnv => ({ connection: conn, pairedHost: "127.0.0.1", storage: "emmc", onAsiairNetwork: async () => true });
const bytes = (n: number, seed: number) => Uint8Array.from({ length: n }, (_, i) => (i * seed + (i >> 8)) & 255);

test("writes a 2.5 MB master in many WRITEs, byte-exact, into StarParty/<party>/<target>/", { skip: !haveImpacket && "no impacket" }, async () => {
  const data = bytes(2_500_000, 31);
  const [f] = await sendToAsiair([{ party: "Dark Sky Friday", target: "M42", filter: "SHO", date: "2026-11-14", data }], env());
  assert.equal(f.path, "StarParty/Dark_Sky_Friday/M42/M42_SHO_masters_20261114.fits");
  assert.equal(sha(readFileSync(join(root, f.path))), sha(data));
  assert.deepEqual(readdirSync(join(root, f.folder)).filter((n) => n.endsWith(".part")), []);
});

test("an existing file with that name is never touched; the new one gets _2", { skip: !haveImpacket && "no impacket" }, async () => {
  const dir = join(root, "StarParty/Dark_Sky_Friday/M42");
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, "M42_Ha_masters_20261114.fits"), "MY OWN FILE");
  const before = statSync(join(dir, "M42_Ha_masters_20261114.fits")).mtimeMs;
  const data = bytes(70_000, 7);
  const [f] = await sendToAsiair([{ party: "Dark Sky Friday", target: "M42", filter: "Ha", date: "2026-11-14", data }], env());
  assert.equal(f.name, "M42_Ha_masters_20261114_2.fits");
  assert.equal(readFileSync(join(dir, "M42_Ha_masters_20261114.fits"), "utf8"), "MY OWN FILE");
  assert.equal(statSync(join(dir, "M42_Ha_masters_20261114.fits")).mtimeMs, before);
  assert.equal(sha(readFileSync(join(dir, f.name))), sha(data));
  const [g] = await sendToAsiair([{ party: "Dark Sky Friday", target: "M42", filter: "Ha", date: "2026-11-14", data }], env());
  assert.equal(g.name, "M42_Ha_masters_20261114_3.fits");
});

test("free space is read from the share before writing", { skip: !haveImpacket && "no impacket" }, async () => {
  const fs = await conn.withTree("EMMC Images", (t) => t.freeSpace(""));
  assert.ok(Number.isFinite(fs.free) && fs.free > 0 && fs.total >= fs.free);
});
