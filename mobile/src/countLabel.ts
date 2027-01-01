/** Count labels that stay grammatical at 0, 1, and many. */
export function countLabel(count: number, singular: string, plural = `${singular}s`): string {
  const n = Number.isFinite(count) ? count : 0;
  return `${n} ${n === 1 ? singular : plural}`;
}

export function hoursLabel(hours: number): string {
  const value = Number.isFinite(hours) ? hours : 0;
  return `${value.toFixed(1)} ${value === 1 ? "hr" : "hrs"}`;
}
