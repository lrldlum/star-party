// RA / Dec typed by a person: sexagesimal ("05h35m17.3s", "5:35:17", "05 35 17.3"; "-05°23'28\"", "-5:23:28",
// "-5d23m28s") or decimal degrees ("83.82", "-5.39"; RA with an "h" is decimal hours: "5.588h").
// Returns degrees, or an error sentence for the person.

type Parsed = { deg: number } | { error: string };

const norm = (s: string) => s.trim().replace(/[−–]/g, "-").replace(/[″"]/g, "s").replace(/[′']/g, "m").replace(/\s+/g, " ");

function sexParts(s: string): number[] | null {
  // "05h35m17.3s" / "-5d23m28s" / "-5°23m28s" / "5:35:17" / "5 35 17.3" -> numbers (sign handled by caller)
  const body = s.replace(/^[+-]/, "");
  if (!/^\d/.test(body)) return null; // "M42" is a name, not 42 hours
  const parts = body.split(/[hdms°:\s]+/i).filter(Boolean);
  if (!parts.length || parts.length > 3 || !parts.every((p) => /^\d+(\.\d+)?$/.test(p))) return null;
  return parts.map(Number);
}

function fromSex(parts: number[]): number | string {
  const [a, m = 0, sec = 0] = parts;
  if (m >= 60 || sec >= 60) return "minutes and seconds must be under 60";
  if (parts.length > 1 && !Number.isInteger(a)) return "only the last part can have decimals";
  if (parts.length > 2 && !Number.isInteger(m)) return "only the last part can have decimals";
  return a + m / 60 + sec / 3600;
}

export function parseRa(input: string): Parsed {
  const s = norm(input);
  if (!s) return { error: "Enter an RA, e.g. 05h35m17s or 83.82" };
  if (/^-/.test(s)) return { error: "RA cannot be negative" };
  const decimalHours = /^\d+(\.\d+)?\s*h$/i.exec(s);
  if (decimalHours) {
    const h = parseFloat(s);
    return h < 24 ? { deg: h * 15 } : { error: "RA hours must be under 24" };
  }
  if (/^\+?\d+(\.\d+)?\s*°?$/.test(s)) {
    const d = parseFloat(s.replace("+", ""));
    return d < 360 ? { deg: d } : { error: "RA in degrees must be under 360 (or use hours: 05h35m17s)" };
  }
  const parts = sexParts(s);
  if (!parts) return { error: `"${input.trim()}" is not an RA. Use 05h35m17s, 05:35:17 or decimal degrees 83.82` };
  const h = fromSex(parts);
  if (typeof h === "string") return { error: `RA: ${h}` };
  return h < 24 ? { deg: h * 15 } : { error: "RA hours must be under 24" };
}

export function parseDec(input: string): Parsed {
  const s = norm(input);
  if (!s) return { error: "Enter a Dec, e.g. -05°23'28\" or -5.39" };
  const sign = s.startsWith("-") ? -1 : 1;
  let deg: number;
  if (/^[+-]?\d+(\.\d+)?\s*°?$/.test(s)) deg = Math.abs(parseFloat(s.replace("°", "")));
  else {
    const parts = sexParts(s);
    if (!parts) return { error: `"${input.trim()}" is not a Dec. Use -05°23'28", -05:23:28 or decimal degrees -5.39` };
    const d = fromSex(parts);
    if (typeof d === "string") return { error: `Dec: ${d}` };
    deg = d;
  }
  return deg <= 90 ? { deg: sign * deg } : { error: "Dec must be between -90 and +90" };
}

/** Both, or the first problem. */
export function parseRaDec(ra: string, dec: string): { ra: number; dec: number } | { error: string } {
  const r = parseRa(ra);
  if ("error" in r) return r;
  const d = parseDec(dec);
  if ("error" in d) return d;
  return { ra: Math.round(r.deg * 1e6) / 1e6, dec: Math.round(d.deg * 1e6) / 1e6 };
}
