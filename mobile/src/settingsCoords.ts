const DECIMAL = /^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$/;

/** Parse a Settings coordinate. Blank strings and non-decimal forms such as "0x10" are rejected. */
export function parseCoord(value: string, min: number, max: number): { error: string } | { value: number } {
  const trimmed = value.trim();
  if (!trimmed) return { error: "Enter both latitude and longitude." };
  if (!DECIMAL.test(trimmed)) return { error: "Use a plain decimal number." };
  const next = Number(trimmed);
  if (!Number.isFinite(next) || next < min || next > max) return { error: `Use a number from ${min} to ${max}.` };
  return { value: next };
}
