// Phase 1 live dashboard view model. Pure data, so node:test can check the states
// without rendering React Native. The phone is the joiner view: a free-space line,
// never the host's byte counts.

import { formatStackWeightBreakdown, formatStackWeightPct, stackWeightPct } from "./stackWeight";

export type RigStatus = "imaging" | "uploading" | "idle" | "offline" | "clouds";
export type DashboardRole = "host" | "joiner";

export type TelemetryRig = {
  member_id?: string;
  rig_id?: string | number | null;
  rig_name?: string | null;
  name?: string;
  host?: boolean;
  role?: string | null;
  status?: string;
  filter?: string | null;
  exposure_s?: number | null;
  target?: string | null;
  last_frame_at?: string | null;
  upload_state?: string;
  upload_progress?: number | null;
  queued_count?: number;
  photo_url?: string | null;
  camera?: string | null;
  scope?: string | null;
  hours_accepted?: number;
  stack_weight?: number | null;
  stack_weight_pct?: number | null;
  weight_breakdown?: { noise?: number | null; sharpness?: number | null; overlap?: number | null; fwhm_unit?: string | null } | null;

  sky?: { sky_median_adu?: number | null; sky_mad_adu?: number | null; sky_flux_per_s?: number | null } | null;
  bortle?: { bortle?: number | null; source?: string | null } | null;
};

export type TelemetryPayload = {
  live?: boolean;
  party?: { name?: string; target?: string | null; live?: boolean; status?: string; created_at?: string | null } | null;
  preview?: { version?: number; age_s?: number | null; paused?: boolean; updated_at?: string | null } | null;
  array?: TelemetryRig[];
  members?: Array<{
    member_id?: string;
    frames_accepted?: number;
    frames_rejected?: number;
    accept_rate?: number | null;
    hours_uploaded?: number;
    hours_accepted?: number;
  }>;
  totals?: {
    online?: number;
    array_size?: number;
    integration_hours?: number;
    accept_rate?: number | null;
    frames_accepted?: number;
    frames_rejected?: number;
    frames_received?: number;
    by_filter?: Record<string, { integration_s?: number; frames_accepted?: number; goal_hours?: number }>;
  };
  filter_goals?: Array<{ rig_id?: string | number; member_id?: string; goals?: Record<string, number> }>;
  subs?: Array<{
    id?: string;
    member?: string;
    filename?: string | null;
    rig?: string | null;
    stack_weight?: number | null;
    stack_weight_pct?: number | null;
    weight_breakdown?: { noise?: number | null; sharpness?: number | null; overlap?: number | null } | null;
  }>;
  storage?: {
    used_bytes?: number;
    free_bytes?: number;
    free_pct?: number | null;
    free_gb?: number | null;
    total_gb?: number | null;
  } | null;
};

export type DashRig = {
  id: string;
  name: string;
  host: boolean;
  cohost: boolean;
  memberId: string;
  status: RigStatus;
  opacity: number;
  filter: string;
  exposure: string;
  target: string;
  age: string;
  upload: string;
  progress: number | null;
  accepted: number;
  rejected: number;
  rate: string;
  hoursUp: string;
  hoursAcc: string;
  integrationText: string;
  exposureLine: string;
  photo: string | null;
  stackWeightPct: number | null;
  stackWeightText: string;
  stackWeightDetail: string;
  subs: Array<{ id: string; label: string; stackWeightText: string; stackWeightDetail: string }>;

  skyLabel: string | null;
  bortle: number | null;
  bortleSource: string | null;
};

export type DashStorage = {
  showsBytes: boolean;
  line: string | null;
  freeGb: number | null;
  usedGb: number | null;
  totalGb: number | null;
  usedPct: number | null;
};

export type DashboardView = {
  empty: boolean;
  live: boolean;
  name: string;
  title: string;
  onlineLabel: string;
  countsLabel: string;
  integration: string;
  accept: string;
  accepted: number;
  rejected: number;
  rigs: DashRig[];
  storage: DashStorage;
  integrationHours: number;
  activeCount: number;
  rigCount: number;
  filters: Array<{ name: string; hours: string; hoursNumber: number; frames: number; share: number; goalHours: number | null; percent: number | null }>;
};

const STATUSES: RigStatus[] = ["imaging", "uploading", "idle", "offline", "clouds"];

export function rigOpacity(status: string): number {
  if (status === "offline") return 0.55;
  if (status === "idle") return 0.85;
  return 1;
}

export function formatHours(hours: number): string {
  const minutes = Math.round(hours * 60);
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}

const ROLE_NAMES = new Set(["host", "guest", "member"]);

export function rigTitle(row: { name?: string | null; rig_name?: string | null }): string {
  const rig = (row.rig_name || "").trim();
  const member = (row.name || "").trim();
  if (rig && !ROLE_NAMES.has(rig.toLowerCase())) return rig;
  if (member && !ROLE_NAMES.has(member.toLowerCase())) return member;
  return "Rig";
}

export function exposureLine(filter: string | null | undefined, exposureS: number | null | undefined, lastFrameAt: string | null | undefined, now: Date, status: string): string {
  const name = !filter || filter === "—" || filter === "Other" ? "OSC / no filter" : filter;
  if (exposureS == null) return name;
  const seconds = Math.max(0, Math.round(exposureS));
  let clock = "";
  if (lastFrameAt && (status === "imaging" || status === "uploading")) {
    const start = Date.parse(lastFrameAt);
    if (!Number.isNaN(start)) {
      const elapsed = Math.min(seconds, Math.max(0, Math.round((now.getTime() - start) / 1000)));
      clock = ` (${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")})`;
    }
  }
  return `${name} ${seconds} s${clock}`;
}

export function liveTimeLabel(start: string | null | undefined, now = new Date(), live = true): string {
  if (!live) return "—";
  const parsed = start ? Date.parse(start) : Number.NaN;
  if (!Number.isFinite(parsed)) return "0m";
  const minutes = Math.max(0, Math.floor((now.getTime() - parsed) / 60000));
  const hours = Math.floor(minutes / 60);
  return hours > 0 ? `${hours}h ${String(minutes % 60).padStart(2, "0")}m` : `${minutes}m`;
}

export function sessionDataLabel(usedGb: number | null, line: string | null, live: boolean): string {
  if (usedGb != null) return `${usedGb.toFixed(1)} GB`;
  if (line) return line;
  return live ? "—" : "—";
}

export function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

export function contributorKey(row: { member_id?: string | null; rig_id?: string | number | null }): string {
  const member = String(row.member_id || "");
  const rig = row.rig_id == null || row.rig_id === "" ? "" : String(row.rig_id);
  return rig ? `${member}:${rig}` : member;
}

export function mergeContributorRows(rows: TelemetryRig[]): TelemetryRig[] {
  const named = new Map<string, TelemetryRig>();
  const loose: TelemetryRig[] = [];
  for (const row of rows) {
    if (row.rig_id == null || row.rig_id === "") loose.push(row);
    else named.set(contributorKey(row), { ...row });
  }
  for (const row of loose) {
    const member = String(row.member_id || "");
    const matches = [...named.values()].filter((item) => String(item.member_id || "") === member);
    if (matches.length === 1) {
      const home = matches[0];
      home.hours_accepted = (home.hours_accepted || 0) + (row.hours_accepted || 0);
      if (!home.last_frame_at || (row.last_frame_at && row.last_frame_at > home.last_frame_at)) {
        home.last_frame_at = row.last_frame_at;
        home.status = row.status || home.status;
        home.filter = row.filter || home.filter;
        home.exposure_s = row.exposure_s ?? home.exposure_s;
      }
      continue;
    }
    const key = contributorKey(row) || member || String(row.name || "");
    if (!named.has(key)) named.set(key, { ...row });
  }
  return [...named.values()];
}

export function withJoinedMembers(rows: TelemetryRig[], members: Array<{ id?: number | string; display_name?: string; is_host?: boolean; role?: string | null }> | undefined): TelemetryRig[] {
  const seen = new Set(rows.map((row) => String(row.member_id || "")));
  const extra = (members || []).flatMap((member) => {
    const id = String(member.id ?? "");
    if (!id || seen.has(id)) return [];
    seen.add(id);
    return [{ member_id: id, name: member.display_name || "Member", host: !!member.is_host, role: member.role || null, status: "idle", hours_accepted: 0 }];
  });
  const byId = new Map((members || []).map((member) => [String(member.id ?? ""), member]));
  return [...rows, ...extra].map((row) => {
    const member = byId.get(String(row.member_id || ""));
    if (!member) return row;
    return { ...row, host: row.host || !!member.is_host, role: member.role || row.role || null };
  });
}

export function formatChatTime(iso: string | undefined, timeZone?: string): string {
  if (!iso) return "";
  const trimmed = iso.trim();
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(trimmed);
  const normalized = hasZone ? trimmed : `${trimmed.replace(" ", "T")}Z`;
  const when = new Date(normalized);
  if (Number.isNaN(when.getTime())) return "";
  return when.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone });
}

export function goalFields(rigFilters: string[], saved: string[] = []): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const name of [...rigFilters, ...saved]) {
    const label = !name || name === "Other" ? "OSC / no filter" : name;
    if (seen.has(label)) continue;
    seen.add(label);
    out.push(label);
  }
  return out;
}

export function goalLabel(name: string): { text: string; title?: string } {
  if (name === "OSC / no filter") return { text: "OSC", title: "OSC / no filter" };
  return { text: name };
}

export function formatAgo(seconds: number | null): string {
  if (seconds == null || Number.isNaN(seconds)) return "—";
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")} m ago`;
}

export function uploadText(state: string | undefined, progress: number | null | undefined, queued: number | undefined): { text: string; progress: number | null } {
  if (state === "accepted" || state === "synced") return { text: "Synced", progress: null };
  if (state === "processing" || state === "uploading") {
    const pct = progress == null ? 0 : Math.max(0, Math.min(100, Math.round(progress)));
    return { text: `Uploading ${pct}%`, progress: pct };
  }
  if (state === "queued") return { text: `Queued · ${queued || 0}`, progress: null };
  if (state === "rejected") return { text: "Last rejected", progress: null };
  if (state === "failed") return { text: "Failed", progress: null };
  return { text: "—", progress: null };
}

export function storageForRole(storage: TelemetryPayload["storage"], role: DashboardRole): DashStorage {
  const hidden: DashStorage = { showsBytes: false, line: null, freeGb: null, usedGb: null, totalGb: null, usedPct: null };
  if (!storage) return hidden;
  if (role === "joiner") {
    if (storage.free_gb == null && storage.free_pct == null) return hidden;
    const free = storage.free_gb ?? null;
    const total = storage.total_gb ?? null;
    const usedPct = storage.free_pct == null ? null : Math.round(100 - storage.free_pct);
    const line = free == null || total == null ? null : `Host PC · ${Math.round(free)} GB free of ${Math.round(total)} GB`;
    return { showsBytes: false, line, freeGb: free, usedGb: null, totalGb: total, usedPct };
  }
  if (storage.used_bytes == null && storage.free_gb != null && storage.total_gb != null) {
    const line = `Host PC · ${Math.round(storage.free_gb)} GB free of ${Math.round(storage.total_gb)} GB`;
    return { showsBytes: false, line, freeGb: storage.free_gb, usedGb: null, totalGb: storage.total_gb, usedPct: storage.free_pct == null ? null : Math.round(100 - storage.free_pct) };
  }
  if (storage.used_bytes == null || storage.free_bytes == null) return hidden;
  const gb = 1024 ** 3;
  const used = storage.used_bytes / gb;
  const free = storage.free_bytes / gb;
  const total = used + free;
  const usedPct = total ? Math.round(used / total * 100) : 0;
  return {
    showsBytes: true,
    line: `${free.toFixed(1)} GB free · ${used.toFixed(1)} of ${Math.round(total)} GB used`,
    freeGb: Math.round(free * 10) / 10,
    usedGb: Math.round(used * 10) / 10,
    totalGb: Math.round(total),
    usedPct,
  };
}

function asStatus(value: string | undefined): RigStatus {
  return (STATUSES as string[]).includes(value || "") ? value as RigStatus : "offline";
}

function ageSeconds(stamp: string | null | undefined, now: Date): number | null {
  if (!stamp) return null;
  const parsed = Date.parse(stamp);
  if (Number.isNaN(parsed)) return null;
  return Math.max(0, Math.round((now.getTime() - parsed) / 1000));
}

export function dashboardState(payload: TelemetryPayload | null | undefined, role: DashboardRole, now: Date = new Date(), options: { closed?: boolean; members?: Array<{ id?: number | string; display_name?: string; is_host?: boolean; role?: string | null }> } = {}): DashboardView {
  const body = payload || {};
  const array = withJoinedMembers(mergeContributorRows(Array.isArray(body.array) ? body.array : []), options.members);
  const members = new Map((body.members || []).map((row) => [String(row.member_id), row]));
  const counts = { imaging: 0, uploading: 0, idle: 0, offline: 0, clouds: 0 };
  const goalsByRig = new Map<string, Record<string, number>>();
  for (const goal of body.filter_goals || []) {
    if (goal.rig_id == null) continue;
    goalsByRig.set(String(goal.rig_id), { ...(goalsByRig.get(String(goal.rig_id)) || {}), ...(goal.goals || {}) });
  }
  const rigs: DashRig[] = array.map((row) => {
    let status = asStatus(row.status);
    if (options.closed && (status === "imaging" || status === "uploading")) status = "idle";
    counts[status] += 1;
    const stats = members.get(String(row.member_id)) || {};
    const upload = uploadText(row.upload_state, row.upload_progress, row.queued_count);
    const rate = stats.accept_rate;
    const hours = row.hours_accepted != null ? row.hours_accepted : (stats.hours_accepted || 0);
    const rigGoals = row.rig_id == null ? null : goalsByRig.get(String(row.rig_id));
    const goalSum = rigGoals ? Object.values(rigGoals).reduce((sum, value) => sum + (value > 0 ? value : 0), 0) : 0;
    const integrationText = goalSum > 0
      ? `${hours.toFixed(1)} hr / ${goalSum.toFixed(1)} hr · ${Math.round(hours / goalSum * 100)}%`
      : `${hours.toFixed(1)} hr`;
    return {
      id: String(row.rig_id || row.member_id || row.name || ""),
      name: rigTitle(row),
      host: !!row.host,
      cohost: !row.host && String(row.role || "").toLowerCase().replace("_", "-") === "co-host",
      memberId: String(row.member_id || ""),
      status,
      opacity: rigOpacity(status),
      filter: row.filter || "OSC / no filter",
      exposure: row.exposure_s == null ? "" : `${Math.round(row.exposure_s)} s`,
      exposureLine: exposureLine(row.filter, row.exposure_s, row.last_frame_at, now, status),
      target: row.target || "",
      age: formatAgo(ageSeconds(row.last_frame_at, now)),
      upload: upload.text,
      progress: upload.progress,
      accepted: stats.frames_accepted || 0,
      rejected: stats.frames_rejected || 0,
      rate: rate == null ? "—" : `${Math.round(rate * 100)}%`,
      hoursUp: (stats.hours_uploaded || 0).toFixed(2),
      hoursAcc: hours.toFixed(2),
      integrationText,
      photo: row.photo_url || null,
      stackWeightPct: stackWeightPct(row),
      stackWeightText: formatStackWeightPct(row),
      stackWeightDetail: formatStackWeightBreakdown(row.weight_breakdown),
      subs: (body.subs || [])
        .filter((sub) => String(sub.member || "") === String(row.member_id || "") && (!row.rig_id || !sub.rig || String(sub.rig) === String(row.rig_id) || String(sub.rig) === String(row.rig_name || "")))
        .map((sub) => ({
          id: String(sub.id || sub.filename || ""),
          label: sub.filename || String(sub.id || "Sub"),
          stackWeightText: formatStackWeightPct(sub),
          stackWeightDetail: formatStackWeightBreakdown(sub.weight_breakdown),
        })),

      skyLabel: row.sky?.sky_flux_per_s == null ? null : `${Number(row.sky.sky_flux_per_s) >= 10 ? Number(row.sky.sky_flux_per_s).toFixed(1) : Number(row.sky.sky_flux_per_s).toFixed(2)} ADU/s`,
      bortle: row.bortle?.bortle ?? null,
      bortleSource: row.bortle?.source ?? null,
    };
  });
  const empty = rigs.length === 0;
  const online = rigs.filter((row) => row.status === "imaging" || row.status === "uploading").length;
  const size = rigs.length;
  const hours = body.totals?.integration_hours || 0;
  const accepted = body.totals?.frames_accepted || 0;
  const rejected = body.totals?.frames_rejected || 0;
  const rate = body.totals?.accept_rate;
  const goalTotals: Record<string, number> = {};
  for (const row of body.filter_goals || []) {
    for (const [name, hours] of Object.entries(row.goals || {})) {
      if (hours > 0) goalTotals[name] = (goalTotals[name] || 0) + hours;
    }
  }
  const filters = Object.entries(body.totals?.by_filter || {}).map(([name, bucket]) => ({
    name,
    seconds: bucket.integration_s || 0,
    frames: bucket.frames_accepted || 0,
    goalHours: bucket.goal_hours && bucket.goal_hours > 0 ? bucket.goal_hours : (goalTotals[name] || null),
  }));
  for (const [name, hours] of Object.entries(goalTotals)) {
    if (!filters.some((row) => row.name === name)) filters.push({ name, seconds: 0, frames: 0, goalHours: hours });
  }
  const max = Math.max(1, ...filters.map((row) => row.seconds));
  const target = body.party?.target || "";
  return {
    empty,
    live: !!(body.live ?? body.party?.live),
    name: body.party?.name || (empty ? "—" : "Star Party"),
    title: target === "M42" ? "M42 · Orion Nebula" : (target || "—"),
    onlineLabel: empty ? "—" : `${online}/${size}`,
    countsLabel: `${counts.imaging} imaging · ${counts.uploading} uploading · ${counts.idle} idle · ${counts.offline} offline`,
    integration: empty ? "—" : formatHours(hours),
    accept: rate == null ? "—" : `${(rate * 100).toFixed(1)}%`,
    accepted,
    rejected,
    rigs,
    integrationHours: hours,
    activeCount: online,
    rigCount: size,
    storage: storageForRole(body.storage, role),
    filters: filters.map((row) => {
      const hoursNumber = row.seconds / 3600;
      const goal = row.goalHours && row.goalHours > 0 ? row.goalHours : null;
      const percent = goal ? hoursNumber / goal : null;
      return {
        name: row.name,
        hours: formatHours(hoursNumber),
        hoursNumber,
        frames: row.frames,
        share: goal ? Math.min(1, hoursNumber / goal) : row.seconds / max,
        goalHours: goal,
        percent,
      };
    }),
  };
}
