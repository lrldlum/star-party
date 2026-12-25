/** Spectator-facing plain-language labels. Pure mapping so Spectator Link can reuse it. */

export const PLAIN_LANGUAGE_KEY = "sp-plain-language";

export type PlainLanguageRole = string | null | undefined;

const LABELS: Record<string, { jargon: string; plain: string }> = {
  totalIntegration: { jargon: "Total Integration", plain: "Total exposure so far" },
  integrationByFilter: { jargon: "Integration by Filter", plain: "Exposure by color filter" },
  integration: { jargon: "Integration", plain: "Exposure so far" },
  acceptedFrames: { jargon: "Accepted Frames", plain: "Photos kept" },
  rejected: { jargon: "Rejected", plain: "Photos skipped" },
  activeRigs: { jargon: "Active Rigs", plain: "Telescopes imaging" },
  activeRig: { jargon: "Active Rig", plain: "Telescope imaging" },
  sessionData: { jargon: "Session Data", plain: "Storage used" },
  sessionStats: { jargon: "Session Stats", plain: "Tonight’s numbers" },
  contributors: { jargon: "Contributors", plain: "People imaging" },
  currentExposure: { jargon: "Current Exposure", plain: "Now photographing" },
  rigLocation: { jargon: "Rig / Location", plain: "Telescope" },
  liveTime: { jargon: "Live Time", plain: "Time so far" },
  liveStack: { jargon: "Live Stack", plain: "Live picture" },
  compatibleFraming: { jargon: "Compatible framing", plain: "Matching telescope view" },
  framingDiffers: { jargon: "Framing differs", plain: "Telescope view differs" },
  differentFraming: { jargon: "Different framing", plain: "Different telescope view" },
  compatibilityUnknown: { jargon: "Compatibility unknown", plain: "Telescope match unknown" },
  osc: { jargon: "OSC", plain: "Color camera" },
  oscNoFilter: { jargon: "OSC / no filter", plain: "Color camera" },
  collaborativeSession: { jargon: "Collaborative Session", plain: "Live star party" },
};

const FILTERS: Record<string, string> = {
  OSC: "Color camera",
  "OSC / no filter": "Color camera",
  L: "Clear / brightness",
  R: "Red",
  G: "Green",
  B: "Blue",
  Ha: "Hydrogen (red)",
  OIII: "Oxygen (teal)",
  SII: "Sulfur (red)",
};

export function defaultPlainLanguage(role: PlainLanguageRole): boolean {
  return String(role || "").toLowerCase() === "spectator";
}

export function resolvePlainLanguage(role: PlainLanguageRole, stored: boolean | null): boolean {
  if (stored === true || stored === false) return stored;
  return defaultPlainLanguage(role);
}

export function uiLabel(key: keyof typeof LABELS | string, plain: boolean): string {
  const row = LABELS[key];
  if (!row) return key;
  return plain ? row.plain : row.jargon;
}

export function filterDisplayName(name: string | null | undefined, plain: boolean): string {
  const raw = (name || "").trim();
  if (!raw) return plain ? "Color camera" : "OSC";
  if (!plain) return raw === "OSC / no filter" ? "OSC" : raw;
  return FILTERS[raw] || FILTERS[raw.toUpperCase()] || raw;
}

export function formatExposureHours(hours: number, plain: boolean): string {
  if (!Number.isFinite(hours)) return "—";
  if (!plain) return `${hours.toFixed(1)} hr`;
  const minutes = Math.max(0, Math.round(hours * 60));
  if (minutes < 60) return `${minutes} min`;
  const whole = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${whole} hr ${rest} min` : `${whole} hr`;
}

export function compatibleFramingLabel(compatible: boolean | null | undefined, plain: boolean): string | null {
  if (compatible == null) return plain ? uiLabel("compatibilityUnknown", true) : null;
  if (compatible) return uiLabel("compatibleFraming", plain);
  return uiLabel(plain ? "framingDiffers" : "framingDiffers", plain);
}

export function jargonCompatibleLabel(compatible: boolean | null | undefined): string {
  if (compatible === true) return "Compatible framing";
  if (compatible === false) return "Different framing";
  return "Compatibility unknown";
}

export function framingLabel(compatible: boolean | null | undefined, plain: boolean): string {
  if (!plain) return jargonCompatibleLabel(compatible);
  if (compatible === true) return uiLabel("compatibleFraming", true);
  if (compatible === false) return uiLabel("differentFraming", true);
  return uiLabel("compatibilityUnknown", true);
}
