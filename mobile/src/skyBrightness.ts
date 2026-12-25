export type SkyBrightness = {
  sky_median_adu?: number | null;
  sky_mad_adu?: number | null;
  sky_flux_per_s?: number | null;
  subs?: number;
};

/** Live preview URLs carry `t=`; reuse that token for the dark-sky live PNG. */
export function previewToken(url: string | null | undefined): string {
  const match = /[?&]t=([0-9a-f]+)/i.exec(url || "");
  return match ? match[1] : "";
}

export function darkSkyLiveUrl(server: string, stackId: string | null | undefined, version: number | string | null | undefined, previewUrl?: string | null): string | null {
  if (!stackId) return null;
  const token = previewToken(previewUrl);
  const q = `v=${version ?? 0}${token ? `&t=${token}` : ""}`;
  return `${server}/api/stacks/${stackId}/live/dark-sky.png?${q}`;
}

/** Compact label shown beside a Bortle chip: "12.3 ADU/s". */
export function skyBrightnessLabel(sky: SkyBrightness | null | undefined): string | null {
  if (!sky || sky.sky_flux_per_s == null || !Number.isFinite(Number(sky.sky_flux_per_s))) return null;
  const flux = Number(sky.sky_flux_per_s);
  const digits = flux >= 10 ? 1 : 2;
  return `${flux.toFixed(digits)} ADU/s`;
}

/** Detail line: flux, median ADU and MAD. */
export function skyBrightnessDetail(sky: SkyBrightness | null | undefined): string | null {
  const label = skyBrightnessLabel(sky);
  if (!label || !sky) return label;
  const bits = [label];
  if (sky.sky_median_adu != null && Number.isFinite(Number(sky.sky_median_adu))) {
    bits.push(`${Math.round(Number(sky.sky_median_adu))} ADU`);
  }
  if (sky.sky_mad_adu != null && Number.isFinite(Number(sky.sky_mad_adu))) {
    bits.push(`MAD ${Number(sky.sky_mad_adu).toFixed(1)}`);
  }
  return bits.join(" · ");
}
