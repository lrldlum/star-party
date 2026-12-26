// Client-side pre-upload quality gate. Same reject codes and thresholds as
// backend/app/engine/stars.py assess() and frame_gate.py, run on the phone or
// web client before a light is sent. Calibration frames always pass. Files are
// only read.

import { FITS_BLOCK, parseFitsHeader } from "./fits";

export const SKIP_PREFIX = "Skipped before upload: ";
export const MIN_STARS = 8;
export const MAX_ECC = 0.72;
export const MIN_FWHM = 0.8;
export const HFR_CAP_PX = 8.0;
export const HFR_REL = 1.6;
export const STAR_REL = 0.5;
export const MIN_BASELINE = 3;
export const MIN_ANALYZE_EDGE = 32;
export const SKY_SPIKE_REL = 2.5;

const CAL = new Set(["dark", "flat", "bias", "darkflat", "dark_flat", "flatdark"]);

export type PreuploadDecision = {
  accept: boolean;
  code?: string | null;
  reason?: string | null;
  skipMessage?: string | null;
  starCount: number;
  hfrPx?: number | null;
  fwhmPx?: number | null;
  eccentricity?: number | null;
  skyMedian?: number | null;
  skippedAnalysis?: boolean;
};

export type ReadAt = (offset: number, length: number) => Promise<Uint8Array>;

type Star = { x: number; y: number; flux: number; fwhm: number; ecc: number };

type Baseline = { n: number; hfr: number[]; counts: number[]; skies: number[] };

const REASON: Record<string, string> = {
  few_stars: "clouds / low star count",
  low_star_count: "clouds / low star count",
  trail: "star trails",
  satellite_trail: "star trails",
  high_hfr: "defocused / high HFR",
  unresolved: "defocused / high HFR",
  sky_spike: "clouds / low star count",
};

export function isCalibration(frameType?: string | null): boolean {
  const kind = String(frameType || "light").trim().toLowerCase().replace(/[-_]/g, "");
  return CAL.has(kind) || CAL.has(String(frameType || "").trim().toLowerCase());
}

export function skipMessage(code?: string | null, detail?: string | null): string {
  const label = REASON[String(code || "")] || "low quality";
  return detail ? `${SKIP_PREFIX}${label} (${detail})` : `${SKIP_PREFIX}${label}`;
}

function median(values: number[]): number | null {
  if (!values.length) return null;
  const s = [...values].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : 0.5 * (s[m - 1] + s[m]);
}

function mad(values: number[], med: number): number {
  const dev = values.map((v) => Math.abs(v - med));
  return (median(dev) ?? 0) * 1.4826;
}

export class PreuploadGate {
  enabled = true;
  skipped: { name: string; code?: string | null; skipMessage?: string | null }[] = [];
  forceKeys = new Set<string>();
  private baselines = new Map<string, Baseline>();

  setEnabled(on: boolean) { this.enabled = !!on; }

  allowForce(key: string) { if (key) this.forceKeys.add(key); }

  status() {
    const last = this.skipped[this.skipped.length - 1];
    return {
      enabled: this.enabled,
      skipped: this.skipped.length,
      lastReason: last?.skipMessage ?? null,
      lastCode: last?.code ?? null,
      lastName: last?.name ?? null,
    };
  }

  async evaluateFile(opts: {
    read: ReadAt;
    size: number;
    frameType?: string | null;
    rig?: string;
    key?: string;
    name?: string;
    force?: boolean;
  }): Promise<PreuploadDecision> {
    if (isCalibration(opts.frameType)) {
      return { accept: true, starCount: 0, skippedAnalysis: true, reason: "calibration bypass" };
    }
    if (opts.force || (opts.key && this.forceKeys.has(opts.key))) {
      if (opts.key) this.forceKeys.delete(opts.key);
      return { accept: true, starCount: 0, skippedAnalysis: true, reason: "force upload" };
    }
    if (!this.enabled) {
      return { accept: true, starCount: 0, skippedAnalysis: true, reason: "gate off" };
    }
    try {
      const image = await decodeFitsLuma(opts.read, opts.size);
      if (!image) return { accept: true, starCount: 0, skippedAnalysis: true, reason: "analysis unavailable" };
      const decision = this.score(image.data, image.w, image.h, opts.rig || "default");
      if (!decision.accept) {
        this.skipped.push({ name: opts.name || "frame", code: decision.code, skipMessage: decision.skipMessage });
      } else if (!decision.skippedAnalysis) {
        this.remember(opts.rig || "default", decision);
      }
      return decision;
    } catch {
      return { accept: true, starCount: 0, skippedAnalysis: true, reason: "analysis unavailable" };
    }
  }

  score(data: Float32Array, w: number, h: number, rig = "default"): PreuploadDecision {
    if (Math.min(w, h) < MIN_ANALYZE_EDGE) {
      return { accept: true, starCount: 0, skippedAnalysis: true, reason: "frame too small to score" };
    }
    const stars = detectStars(data, w, h);
    const n = stars.length;
    const sky = median(Array.from(data)) ?? 0;
    if (n === 0) {
      return reject("few_stars", "no stars detected", 0, null, null, 1, sky);
    }
    const top = stars.slice(0, Math.max(5, Math.floor(n / 2)));
    const fwhm = median(top.map((s) => s.fwhm)) ?? 0;
    const ecc = median(top.map((s) => s.ecc)) ?? 1;
    const hfr = 0.5 * fwhm;
    if (n < MIN_STARS) return reject("few_stars", `too few stars (${n})`, n, hfr, fwhm, ecc, sky);
    if (ecc >= MAX_ECC) return reject("trail", `trailed or elongated stars (eccentricity ${ecc.toFixed(2)})`, n, hfr, fwhm, ecc, sky);
    if (fwhm < MIN_FWHM) return reject("unresolved", "stars not resolved (hot pixels or noise)", n, hfr, fwhm, ecc, sky);

    const base = this.baselines.get(rig) ?? { n: 0, hfr: [], counts: [], skies: [] };
    const baseHfr = median(base.hfr);
    const baseN = median(base.counts);
    const baseSky = median(base.skies);
    let limit = HFR_CAP_PX;
    if (base.n >= MIN_BASELINE && baseHfr) limit = Math.min(limit, HFR_REL * baseHfr);
    if (hfr > limit) {
      return reject("high_hfr", `high_hfr: star HFR ${hfr.toFixed(2)} px exceeds limit ${limit.toFixed(2)} px`, n, hfr, fwhm, ecc, sky);
    }
    if (base.n >= MIN_BASELINE && baseN && n < STAR_REL * baseN) {
      return reject("low_star_count", `low_star_count: ${n} stars is below ${Math.round(STAR_REL * 100)}% of the session baseline (${baseN.toFixed(0)})`, n, hfr, fwhm, ecc, sky);
    }
    if (base.n >= MIN_BASELINE && baseSky && sky > SKY_SPIKE_REL * baseSky && baseN && n < 0.7 * baseN) {
      return reject("low_star_count", `low_star_count: sky background spiked above the session median`, n, hfr, fwhm, ecc, sky);
    }
    return { accept: true, starCount: n, hfrPx: hfr, fwhmPx: fwhm, eccentricity: ecc, skyMedian: sky };
  }

  remember(rig: string, d: PreuploadDecision) {
    const base = this.baselines.get(rig) ?? { n: 0, hfr: [], counts: [], skies: [] };
    if (d.hfrPx) base.hfr.push(d.hfrPx);
    base.counts.push(d.starCount);
    if (d.skyMedian != null) base.skies.push(d.skyMedian);
    base.hfr = base.hfr.slice(-20);
    base.counts = base.counts.slice(-20);
    base.skies = base.skies.slice(-20);
    base.n = base.counts.length;
    this.baselines.set(rig, base);
  }
}

function reject(
  code: string, reason: string, n: number, hfr: number | null, fwhm: number | null, ecc: number | null, sky: number,
): PreuploadDecision {
  return {
    accept: false, code, reason, skipMessage: skipMessage(code, reason),
    starCount: n, hfrPx: hfr, fwhmPx: fwhm, eccentricity: ecc, skyMedian: sky,
  };
}

function detectStars(data: Float32Array, w: number, h: number): Star[] {
  const sample: number[] = [];
  const step = Math.max(1, Math.floor(Math.min(w, h) / 64));
  for (let y = 0; y < h; y += step) for (let x = 0; x < w; x += step) sample.push(data[y * w + x]);
  const med = median(sample) ?? 0;
  const noise = Math.max(mad(sample, med), 1e-3);
  const thr = med + 5 * noise;
  const stars: Star[] = [];
  const seen = new Uint8Array(w * h);
  for (let y = 6; y < h - 6; y++) {
    for (let x = 6; x < w - 6; x++) {
      const i = y * w + x;
      const v = data[i];
      if (v < thr || seen[i]) continue;
      if (v < data[i - 1] || v < data[i + 1] || v < data[i - w] || v < data[i + w]) continue;
      const m = moments(data, w, h, x, y, med);
      if (!m) continue;
      stars.push(m);
      const rad = Math.max(2, Math.ceil(m.fwhm));
      for (let yy = Math.max(0, y - rad); yy <= Math.min(h - 1, y + rad); yy++) {
        for (let xx = Math.max(0, x - rad); xx <= Math.min(w - 1, x + rad); xx++) seen[yy * w + xx] = 1;
      }
    }
  }
  stars.sort((a, b) => b.flux - a.flux);
  return stars.slice(0, 400);
}

function moments(data: Float32Array, w: number, h: number, cx: number, cy: number, bg: number): Star | null {
  let flux = 0, sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0;
  const r = 6;
  for (let y = Math.max(0, cy - r); y <= Math.min(h - 1, cy + r); y++) {
    for (let x = Math.max(0, cx - r); x <= Math.min(w - 1, cx + r); x++) {
      const v = Math.max(0, data[y * w + x] - bg);
      flux += v;
      sx += v * x;
      sy += v * y;
    }
  }
  if (flux <= 0) return null;
  const mx = sx / flux, my = sy / flux;
  for (let y = Math.max(0, cy - r); y <= Math.min(h - 1, cy + r); y++) {
    for (let x = Math.max(0, cx - r); x <= Math.min(w - 1, cx + r); x++) {
      const v = Math.max(0, data[y * w + x] - bg);
      sxx += v * (x - mx) * (x - mx);
      syy += v * (y - my) * (y - my);
      sxy += v * (x - mx) * (y - my);
    }
  }
  const cxx = sxx / flux, cyy = syy / flux, cxy = sxy / flux;
  const tmp = Math.sqrt(Math.max(0, (cxx - cyy) * (cxx - cyy) + 4 * cxy * cxy));
  const l1 = 0.5 * (cxx + cyy + tmp);
  const l2 = 0.5 * (cxx + cyy - tmp);
  const a = Math.sqrt(Math.max(l1, 1e-6));
  const b = Math.sqrt(Math.max(l2, 1e-6));
  if (a < 0.3 || b < 0.2 || a > 30) return null;
  const fwhm = 2.3548 * Math.sqrt(a * b);
  const ecc = Math.sqrt(Math.max(0, Math.min(1, 1 - (b / Math.max(a, 1e-6)) ** 2)));
  return { x: mx, y: my, flux, fwhm, ecc };
}

async function readFull(read: ReadAt, offset: number, length: number): Promise<Uint8Array> {
  const out = new Uint8Array(length);
  let have = 0;
  while (have < length) {
    const b = await read(offset + have, length - have);
    if (!b.length) throw new Error("short read");
    out.set(b, have);
    have += b.length;
  }
  return out;
}

/** Decode a 2-D FITS into a downsampled luminance plane. Other formats fail open. */
export async function decodeFitsLuma(read: ReadAt, size: number): Promise<{ data: Float32Array; w: number; h: number } | null> {
  let head = new Uint8Array(0);
  let header = parseFitsHeader(head);
  for (let b = 0; b < 16 && !header.complete; b++) {
    if ((b + 1) * FITS_BLOCK > size) break;
    const chunk = await readFull(read, b * FITS_BLOCK, FITS_BLOCK);
    const next = new Uint8Array(head.length + chunk.length);
    next.set(head);
    next.set(chunk, head.length);
    head = next;
    header = parseFitsHeader(head);
  }
  const W = Number(header.cards.NAXIS1), H = Number(header.cards.NAXIS2);
  const bitpix = Number(header.cards.BITPIX);
  if (!header.complete || Number(header.cards.NAXIS) !== 2 || !(W > 1 && H > 1)) return null;
  if (![8, 16, -32, 32].includes(bitpix) && bitpix !== -32) return null;
  const bpp = Math.abs(bitpix) / 8;
  const bzero = typeof header.cards.BZERO === "number" ? header.cards.BZERO : 0;
  const bscale = typeof header.cards.BSCALE === "number" ? header.cards.BSCALE : 1;
  const maxEdge = 480;
  const scale = Math.max(1, Math.ceil(Math.max(W, H) / maxEdge));
  const outW = Math.max(1, Math.floor(W / scale));
  const outH = Math.max(1, Math.floor(H / scale));
  const data = new Float32Array(outW * outH);
  const rowBytes = W * bpp;
  for (let oy = 0; oy < outH; oy++) {
    const y = Math.min(H - 1, oy * scale);
    const row = await readFull(read, header.headerBytes + y * rowBytes, rowBytes);
    const view = new DataView(row.buffer, row.byteOffset, row.byteLength);
    for (let ox = 0; ox < outW; ox++) {
      const x = Math.min(W - 1, ox * scale);
      data[oy * outW + ox] = sample(view, x, bitpix, bzero, bscale);
    }
  }
  return { data, w: outW, h: outH };
}

function sample(view: DataView, x: number, bitpix: number, bzero: number, bscale: number): number {
  const o = x * (Math.abs(bitpix) / 8);
  let v = 0;
  if (bitpix === 8) v = view.getUint8(o);
  else if (bitpix === 16) v = view.getInt16(o, false);
  else if (bitpix === 32) v = view.getInt32(o, false);
  else if (bitpix === -32) v = view.getFloat32(o, false);
  return v * bscale + bzero;
}

export const clientGate = new PreuploadGate();
