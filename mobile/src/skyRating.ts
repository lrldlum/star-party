/** Sky Checker rating (docs/design/sky_checker/SPEC.md). Computed on the device. */

export type Rate = "g" | "m" | "n" | "t";

const ORDER: Record<Rate, number> = { g: 0, m: 1, n: 2, t: 3 };
const MPH = 2.2369362920544;
/** 7Timer 1 (best) .. 8 (worst) → grid 5 (best) .. 1. */
const TO_FIVE = [5, 5, 4, 3, 2, 2, 1, 1];

export const LOCAL_HOURS = [18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5];

function worst(a: Rate, b: Rate): Rate {
  if (a === "t" || b === "t") return "t";
  return ORDER[b] > ORDER[a] ? b : a;
}

export function toFive(timer: number | null | undefined): number | null {
  if (timer == null || Number.isNaN(timer)) return null;
  const i = Math.round(timer) - 1;
  return i >= 0 && i < TO_FIVE.length ? TO_FIVE[i] : null;
}

/** Low/mid/high combined as 1 − Π(1 − c). Falls back to the provider total. */
export function combinedCloud(total?: number | null, low?: number | null, mid?: number | null, high?: number | null): number | null {
  if (low != null && mid != null && high != null) {
    return Math.round(100 * (1 - (1 - low / 100) * (1 - mid / 100) * (1 - high / 100)));
  }
  return total == null ? null : Math.round(total);
}

export function dewpointF(tf: number, rh: number): number {
  const t = (tf - 32) / 1.8;
  const a = 17.62, b = 243.12;
  const g = Math.log(rh / 100) + (a * t) / (b + t);
  const td = (b * g) / (a - g);
  return td * 1.8 + 32;
}
export function cToF(celsius: number): number { return celsius * 1.8 + 32; }
export function msToMph(ms: number): number { return ms * MPH; }
export function msToKmh(ms: number): number { return ms * 3.6; }

export function cloudCls(v: number | null): Rate | null {
  if (v == null) return null;
  return v <= 20 ? "g" : v <= 50 ? "m" : "n";
}
export function trCls(v: number | null): Rate | null {
  if (v == null) return null;
  return v >= 3 ? "g" : v === 2 ? "m" : "n";
}
export function seeCls(v: number | null): "g" | "m" | null {
  if (v == null) return null;
  return v >= 3 ? "g" : "m";
}
export function rhCls(v: number | null): Rate | null {
  if (v == null) return null;
  return v < 85 ? "g" : v < 95 ? "m" : "n";
}
export function windCls(mph: number | null, gust: number | null): Rate | null {
  if (mph == null) return null;
  const g = gust == null ? mph : gust;
  if (mph <= 10 && g <= 15) return "g";
  if (mph <= 20 && g <= 30) return "m";
  return "n";
}
/** n = high risk (caps the hour at Fair), m = watch (flag only), g = clear. Spread is °F. */
export function dewCls(spreadF: number | null): "g" | "m" | "n" | null {
  if (spreadF == null) return null;
  if (spreadF <= 3) return "n";
  if (spreadF <= 7) return "m";
  return "g";
}

export function narrowbandFilter(filter?: string | null): boolean {
  return /h[\s-]?a|hα|o\s?iii|o3|s\s?ii|s2|dual|tri[\s-]?band|enhanc|extreme|nbz|ultimate/i.test(filter || "");
}

export type HourInput = {
  twilight?: boolean;
  sunAlt?: number | null;
  cloud?: number | null;
  transparency?: number | null;
  seeing?: number | null;
  ignoreSeeing?: boolean;
  ignoreTransparency?: boolean;
  windMph?: number | null;
  gustMph?: number | null;
  spreadF?: number | null;
  moonAlt?: number | null;
  moonIllumPct?: number | null;
  narrowband?: boolean;
};

export function rateHour(h: HourInput): { rating: Rate; dew: ReturnType<typeof dewCls>; reasons: string[] } {
  if (h.twilight || (h.sunAlt != null && h.sunAlt > -18)) {
    return { rating: "t", dew: dewCls(h.spreadF ?? null), reasons: ["twilight"] };
  }
  let rating: Rate = "g";
  const reasons: string[] = [];
  const cloud = cloudCls(h.cloud ?? null);
  if (cloud) { rating = worst(rating, cloud); if (cloud !== "g") reasons.push("cloud"); }
  if (!h.ignoreTransparency) {
    const tr = trCls(h.transparency ?? null);
    if (tr) { rating = worst(rating, tr); if (tr !== "g") reasons.push("transparency"); }
  }
  if (!h.ignoreSeeing && seeCls(h.seeing ?? null) === "m") { rating = worst(rating, "m"); reasons.push("seeing"); }
  const wind = windCls(h.windMph ?? null, h.gustMph ?? null);
  if (wind) { rating = worst(rating, wind); if (wind !== "g") reasons.push("wind"); }
  const dew = dewCls(h.spreadF ?? null);
  if (dew === "n") { rating = worst(rating, "m"); reasons.push("dew"); }
  else if (dew === "m") reasons.push("dew-watch");
  const moonUp = h.moonAlt != null && h.moonAlt >= 10 && h.moonIllumPct != null && h.moonIllumPct >= 25;
  if (moonUp && !h.narrowband) { rating = worst(rating, "m"); reasons.push("moon"); }
  return { rating, dew, reasons };
}

export type RatedHour = HourInput & { localHour: number; rating: Rate; targetAlt?: number | null; tempF?: number | null };

export function bestWindow(hours: RatedHour[], useTarget: boolean): { start: number; end: number } | null {
  let best: [number, number] = [0, 0];
  let i = 0;
  const ok = (h: RatedHour) => h.rating === "g" && (!useTarget || h.targetAlt == null || h.targetAlt >= 30);
  while (i < hours.length) {
    if (ok(hours[i])) {
      let j = i;
      while (j < hours.length && ok(hours[j])) j++;
      if (j - i > best[1] - best[0]) best = [i, j];
      i = j;
    } else i++;
  }
  return best[1] > best[0] ? { start: best[0], end: best[1] } : null;
}

export function hourLabel(h: number): string {
  const hr = ((h % 24) + 24) % 24;
  return `${hr % 12 || 12}${hr < 12 ? " AM" : " PM"}`;
}

export function bestText(hours: RatedHour[], win: { start: number; end: number } | null): string | null {
  if (!win) return null;
  return `${hourLabel(hours[win.start].localHour)} – ${hourLabel(hours[win.end - 1].localHour + 1)}`;
}

export function nightVerdict(hours: { rating: Rate }[]): { rating: Rate; label: string; go: number; fair: number } {
  const go = hours.filter((h) => h.rating === "g").length;
  const fair = hours.filter((h) => h.rating === "m").length;
  if (go >= 9) return { rating: "g", label: "Excellent", go, fair };
  if (go >= 5) return { rating: "g", label: "Good", go, fair };
  if (go + fair >= 5) return { rating: "m", label: "Fair", go, fair };
  return { rating: "n", label: "Poor", go, fair };
}

export const RATE_WORD: Record<Rate, string> = { g: "GO", m: "FAIR", n: "NO", t: "TWL" };
