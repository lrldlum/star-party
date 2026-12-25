// Library helpers (pure): group rows by session date, human durations.
const DAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];
const MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];

export function dayLabel(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "EARLIER";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "EARLIER";
  const label = `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`;
  const same = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  return same ? `${label} · TONIGHT` : label;
}

export function groupByDay<T extends { date?: string | null }>(rows: T[], now: Date = new Date()): { day: string; rows: T[] }[] {
  const out: { day: string; rows: T[] }[] = [];
  for (const r of rows) {
    const day = dayLabel(r.date, now);
    const g = out.find((x) => x.day === day);
    if (g) g.rows.push(r);
    else out.push({ day, rows: [r] });
  }
  return out;
}

export function normalizeRigName(name: string): string {
  return name.trim().toLowerCase().replace(/[_\s]+/g, " ");
}

export function dedupeRigNames(names: Array<string | null | undefined>): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of names) {
    const name = (raw || "").trim();
    if (!name) continue;
    const key = normalizeRigName(name);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(name.includes("_") ? name.replace(/_/g, " ") : name);
  }
  return out;
}

export function duration(seconds: number | null | undefined): string {
  const s = Math.max(0, Math.round(seconds || 0));
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
}
