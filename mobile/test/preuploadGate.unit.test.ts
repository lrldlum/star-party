import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { PreuploadGate, skipMessage } from "../src/asiair/preuploadGate";
import { MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";

function card(key: string, value: string | number | boolean): string {
  if (typeof value === "boolean") return (key.padEnd(8) + "= " + (value ? "T" : "F").padStart(20)).padEnd(80);
  if (typeof value === "number") return (key.padEnd(8) + "= " + String(value).padStart(20)).padEnd(80);
  return (key.padEnd(8) + "= '" + String(value).padEnd(8) + "'").padEnd(80);
}

function writeFits(path: string, pixels: Int16Array, w: number, h: number, imagetyp = "Light") {
  const cards = [
    card("SIMPLE", true), card("BITPIX", 16), card("NAXIS", 2), card("NAXIS1", w), card("NAXIS2", h),
    card("BZERO", 32768), card("BSCALE", 1), card("IMAGETYP", imagetyp), "END".padEnd(80),
  ];
  let header = cards.join("");
  header = header.padEnd(Math.ceil(header.length / 2880) * 2880, " ");
  const raw = Buffer.alloc(pixels.length * 2);
  for (let i = 0; i < pixels.length; i++) raw.writeInt16BE(pixels[i] - 32768, i * 2);
  const pad = (2880 - (raw.length % 2880)) % 2880;
  writeFileSync(path, Buffer.concat([Buffer.from(header, "ascii"), raw, Buffer.alloc(pad)]));
}

function field(w: number, h: number, stars: { x: number; y: number; sx: number; sy: number; peak: number }[], sky = 400) {
  const pix = new Int16Array(w * h);
  pix.fill(sky);
  for (const s of stars) {
    const rad = Math.ceil(4 * Math.max(s.sx, s.sy));
    for (let y = Math.max(0, Math.floor(s.y - rad)); y < Math.min(h, Math.ceil(s.y + rad)); y++) {
      for (let x = Math.max(0, Math.floor(s.x - rad)); x < Math.min(w, Math.ceil(s.x + rad)); x++) {
        const dx = (x - s.x) / s.sx, dy = (y - s.y) / s.sy;
        pix[y * w + x] = Math.min(60000, pix[y * w + x] + Math.round(s.peak * Math.exp(-0.5 * (dx * dx + dy * dy))));
      }
    }
  }
  return pix;
}

function grid(n: number, w: number, h: number, sx: number, sy: number, peak = 8000) {
  const stars = [];
  const cols = Math.ceil(Math.sqrt(n));
  for (let i = 0; i < n; i++) {
    stars.push({ x: 20 + (i % cols) * ((w - 40) / cols), y: 20 + Math.floor(i / cols) * ((h - 40) / cols), sx, sy, peak });
  }
  return stars;
}

async function readFile(path: string) {
  const buf = readFileSync(path);
  return {
    size: buf.length,
    read: async (offset: number, n: number) => new Uint8Array(buf.subarray(offset, offset + n)),
  };
}

test("skip messages use the requested copy", () => {
  assert.equal(skipMessage("trail"), "Skipped before upload: star trails");
  assert.equal(skipMessage("few_stars"), "Skipped before upload: clouds / low star count");
});

test("good lights pass; cloudy, defocused, and trailed lights are rejected", async () => {
  const dir = mkdtempSync(join(tmpdir(), "preupload-"));
  const w = 160, h = 120;
  const good = join(dir, "good.fits");
  const cloud = join(dir, "cloud.fits");
  const soft = join(dir, "soft.fits");
  const trail = join(dir, "trail.fits");
  writeFits(good, field(w, h, grid(36, w, h, 1.3, 1.3)), w, h);
  writeFits(cloud, field(w, h, grid(3, w, h, 1.3, 1.3), 1800), w, h);
  writeFits(soft, field(w, h, grid(36, w, h, 6.5, 6.5)), w, h);
  writeFits(trail, field(w, h, grid(36, w, h, 4.5, 0.7)), w, h);

  const gate = new PreuploadGate();
  const g = await readFile(good);
  const goodD = await gate.evaluateFile({ ...g, frameType: "light", name: "good.fits" });
  assert.equal(goodD.accept, true, JSON.stringify(goodD));

  const cloudD = await gate.evaluateFile({ ...(await readFile(cloud)), frameType: "light", name: "cloud.fits" });
  const softD = await gate.evaluateFile({ ...(await readFile(soft)), frameType: "light", name: "soft.fits" });
  const trailD = await gate.evaluateFile({ ...(await readFile(trail)), frameType: "light", name: "trail.fits" });
  assert.equal(cloudD.accept, false, JSON.stringify(cloudD));
  assert.match(cloudD.skipMessage || "", /Skipped before upload: clouds \/ low star count/);
  assert.equal(softD.accept, false, JSON.stringify(softD));
  assert.equal(trailD.accept, false, JSON.stringify(trailD));
  assert.match(trailD.skipMessage || "", /Skipped before upload: star trails/);
});

test("calibration frames bypass the star gate", async () => {
  const dir = mkdtempSync(join(tmpdir(), "preupload-cal-"));
  const dark = join(dir, "dark.fits");
  writeFits(dark, field(80, 64, [], 300), 80, 64, "Dark");
  const gate = new PreuploadGate();
  const d = await gate.evaluateFile({ ...(await readFile(dark)), frameType: "dark", name: "dark.fits" });
  assert.equal(d.accept, true);
  assert.equal(d.skippedAnalysis, true);
});

test("bad lights never reach the HTTP sender; good lights and darks do", async () => {
  const dir = mkdtempSync(join(tmpdir(), "preupload-q-"));
  const w = 160, h = 120;
  const good = join(dir, "good.fits");
  const trail = join(dir, "trail.fits");
  const dark = join(dir, "dark.fits");
  writeFits(good, field(w, h, grid(36, w, h, 1.3, 1.3)), w, h);
  writeFits(trail, field(w, h, grid(36, w, h, 4.5, 0.7)), w, h);
  writeFits(dark, field(w, h, [], 300), w, h, "Dark");
  const sourceTrail = readFileSync(trail);

  const gate = new PreuploadGate();
  const sent: string[] = [];
  const q = new UploadQueue(new MemoryQueueStore(), async (item) => {
    sent.push(item.filename);
    return { status: 200, body: { sub: { id: item.filename, status: "accepted" } } };
  }, {
    preupload: async (item) => {
      const file = await readFile(item.localPath);
      const decision = await gate.evaluateFile({
        ...file, frameType: item.frameType ?? "light", name: item.filename, force: !!item.forceUpload, key: item.id,
      });
      return decision.accept ? null : (decision.skipMessage || "Skipped before upload");
    },
  });
  await q.init();
  await q.enqueue({ sourceKey: "trail", localPath: trail, filename: "trail.fits", stackId: "s" });
  await q.enqueue({ sourceKey: "dark", localPath: dark, filename: "dark.fits", stackId: "s", frameType: "dark" });
  await q.enqueue({ sourceKey: "good", localPath: good, filename: "good.fits", stackId: "s" });
  await q.pump();
  assert.deepEqual(sent.sort(), ["dark.fits", "good.fits"]);
  assert.equal(q.skipped().length, 1);
  assert.match(q.skipped()[0].error || "", /Skipped before upload: star trails/);
  assert.deepEqual(readFileSync(trail), sourceTrail);

  await q.forceSkipped();
  assert.ok(sent.includes("trail.fits"));
  q.stop();
});
