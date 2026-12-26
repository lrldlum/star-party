// Lifetime points and star quality on Profile, plus the compact session score line
// for the Windows live dashboard. Pure helpers so node:test can check the copy.

export type LifetimeStats = {
  points: number;
  avg_stars: number | null;
  minutes: number;
  rated_minutes?: number;
  accepted_frames: number;
  parties_joined: number;
  parties_hosted: number;
};

export type SessionScore = {
  member: string;
  name?: string;
  points: number;
  avg_stars: number | null;
  minutes?: number;
  is_you?: boolean;
};

export const EMPTY_LIFETIME: LifetimeStats = {
  points: 0,
  avg_stars: null,
  minutes: 0,
  accepted_frames: 0,
  parties_joined: 0,
  parties_hosted: 0,
};

export function asLifetime(raw: Partial<LifetimeStats> | null | undefined): LifetimeStats {
  if (!raw) return { ...EMPTY_LIFETIME };
  return {
    points: Number(raw.points) || 0,
    avg_stars: raw.avg_stars == null ? null : Number(raw.avg_stars),
    minutes: Number(raw.minutes) || 0,
    rated_minutes: raw.rated_minutes == null ? undefined : Number(raw.rated_minutes) || 0,
    accepted_frames: Number(raw.accepted_frames) || 0,
    parties_joined: Number(raw.parties_joined) || 0,
    parties_hosted: Number(raw.parties_hosted) || 0,
  };
}

export function formatPoints(points: number): string {
  return String(Math.round(points)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

export function formatAvgStars(avg: number | null | undefined): string {
  return avg == null || !Number.isFinite(avg) ? "—" : `★ ${avg.toFixed(1)}`;
}

export function formatMinutes(minutes: number): string {
  if (!Number.isFinite(minutes) || minutes <= 0) return "0 min";
  if (minutes >= 60) {
    const hours = minutes / 60;
    return `${hours >= 10 ? Math.round(hours) : hours.toFixed(1)} hr`;
  }
  return `${Math.round(minutes)} min`;
}

export function lifetimeHeadline(stats: LifetimeStats): string {
  return `${formatPoints(stats.points)} pts · ${formatAvgStars(stats.avg_stars)}`;
}

export function sessionScoreLine(row: Pick<SessionScore, "points" | "avg_stars"> | null | undefined): string {
  if (!row) return "No rated frames yet";
  return `${formatPoints(row.points)} pts · ${formatAvgStars(row.avg_stars)}`;
}

export function scoreForMember(rows: SessionScore[] | null | undefined, memberId: string | number | null | undefined): SessionScore | null {
  if (!rows?.length || memberId == null) return null;
  return rows.find((row) => String(row.member) === String(memberId)) ?? null;
}
