type Role = "host" | "guest";

function role(): Role {
  const value = (globalThis as { __STARPARTY_TEST_ROLE?: string }).__STARPARTY_TEST_ROLE;
  return value === "guest" ? "guest" : "host";
}

const picture = () => (globalThis as { __STARPARTY_IMAGE?: string }).__STARPARTY_IMAGE || "";

function phoneParties() {
  return [
    { id: 1, name: "Backyard M42 session", status: "live", state: "active", night_label: "Tonight", host: { id: 1, display_name: "Alex" }, is_host: true, is_member: true, member_count: 4, members: [{ id: 1, display_name: "Alex", is_host: true, shooting: true }, { id: 2, display_name: "East pier", is_host: false, shooting: true }], target: { name: "M42 · Orion Nebula", ra: 83.8, dec: -5.4 }, stack: { accepted_count: 38, total_exposure: 3.1 * 3600, preview_url: picture() || null } },
    { id: 2, name: "Andromeda deck", status: "live", state: "active", night_label: "Tonight", host: { id: 1, display_name: "Alex" }, is_host: true, is_member: true, member_count: 2, members: [{ id: 1, display_name: "Alex", is_host: true, shooting: true }], target: { name: "M31 · Andromeda Galaxy", ra: 10.7, dec: 41.3 }, stack: { accepted_count: 22, total_exposure: 2.1 * 3600, preview_url: picture() || null } },
    { id: 3, name: "Pleiades watch", status: "live", state: "active", night_label: "Tonight", host: { id: 1, display_name: "Alex" }, is_host: true, is_member: true, member_count: 2, members: [{ id: 1, display_name: "Alex", is_host: true, shooting: false }], target: { name: "M45 · Pleiades", ra: 56.8, dec: 24.1 }, stack: { accepted_count: 14, total_exposure: 1.4 * 3600, preview_url: picture() || null } },
    { id: 4, name: "Rosette east", status: "live", state: "active", night_label: "Tonight", host: { id: 5, display_name: "Sam" }, is_host: false, is_member: false, member_count: 1, members: [], target: { name: "NGC 2244 · Rosette Cluster", ra: 97.9, dec: 4.9 }, stack: { accepted_count: 0, total_exposure: 0, preview_url: null }, distance_band_miles: 50, compatible: true },
  ];
}

const chatMessages = () => [
  { id: 1, kind: "chat", body: "First light is in.", display_name: "North pier", user_id: 2, created_at: new Date(Date.now() - 12 * 60 * 1000).toISOString(), deleted: false },
  { id: 2, kind: "chat", body: "Ha frame is uploading.", display_name: "East pier", user_id: 3, created_at: new Date(Date.now() - 8 * 60 * 1000).toISOString(), deleted: false },
  { id: 3, kind: "system", body: "Framing lock v1 (suggested settings, not a command): NGC 2244 · RA 97.900° Dec +4.900° · rotation 0.0°. The ASIAIR stays read-only.", display_name: "Star Party", user_id: null, created_at: new Date(Date.now() - 2 * 60 * 1000).toISOString(), deleted: false },
];

function fixtureMembers() {
  // The empty dashboard page shares the default fixture with the Frames layout
  // page, but it asserts "Waiting for the first sub." and joined members become
  // contributor rows. Keep that page's member list empty.
  const emptyDashboard = typeof location !== "undefined" && location.href.includes("dashboard-empty");
  if (emptyDashboard) return [];
  // Viewer (id 1) already has subs in this party, so the #104 contribute warning
  // stays hidden in layout fixtures that depict an active live room.
  const last = new Date(Date.now() - 60 * 1000).toISOString();
  if (qaFixture()) {
    return [
      { id: 1, display_name: "QA100 Rig A Host", is_host: true, last_sub_at: last },
      { id: 2, display_name: "Joined guest", is_host: false, last_sub_at: last },
    ];
  }
  return [
    { id: 1, display_name: "Host", is_host: true, last_sub_at: last },
    { id: 2, display_name: "East pier", is_host: false, last_sub_at: last },
  ];
}

const party = () => ({
  viewer_id: 1,
  members: fixtureMembers(),
  party: {
    // GET /api/parties/{id} nests members (with last_sub_at) inside party.
    // StarboardLive reads next.members, so the harness must match that shape.
    members: fixtureMembers(),
    id: 1,
    name: "Orion",
    status: closedFixture() ? "closed" : "live",
    state: closedFixture() ? "ended" : "active",
    can_reopen: closedFixture() ? true : undefined,
    is_host: role() === "host",
    is_member: true,
    viewer_signed_in: true,
    my_role: role() === "host" ? "host" : "contributor",
    member_count: qaFixture() ? 2 : 4,
    target: dashFixture() ? { name: "NGC 2244" } : null,
    host: { id: 1, display_name: "Host" },
    stack: {
      engine_stack_id: "abc123",
      frame_warnings: [{ code: "coordinates_missing" }],
      frame_notices: dashFixture() ? [
        { member: "North pier", file: "Light_trail.fits", reason: "trailed or elongated stars (eccentricity 0.72)" },
        { member: "South pier", file: "Light_few.fits", reason: "too few stars (4)" },
        { member: "South pier", file: "Light_other.fits", reason: "this frame is of a different target" },
      ] : [],
      display_look: null,
      preview_url: picture(),
      accepted_count: dashFixture() ? 22 : 1,
      total_exposure: dashFixture() ? 1.9 * 3600 : 180,
      preview_updated_at: new Date().toISOString(),
    },
    created_at: dashFixture() ? new Date(Date.now() - 2.8 * 3600 * 1000).toISOString() : undefined,
    session_starts_at: dashFixture() ? new Date(Date.now() - 2.8 * 3600 * 1000).toISOString() : undefined,
  },
});

function dashFixture() {
  return (globalThis as { __STARPARTY_DASH_FIXTURE?: string }).__STARPARTY_DASH_FIXTURE === "populated";
}

function qaFixture() {
  return (globalThis as { __STARPARTY_QA?: string }).__STARPARTY_QA === "1";
}

function closedFixture() {
  return (globalThis as { __STARPARTY_DASH_CLOSED?: string }).__STARPARTY_DASH_CLOSED === "1" || partyClosed;
}

const telemetry = () => qaFixture() ? {
  party: { name: "Orion", target: "NGC 2244", live: true, status: "live", stack_id: "abc123" },
  live: true,
  array: [
    { member_id: "1", rig_id: null, name: "QA100 Rig A Host", host: true, status: "imaging", filter: "L", exposure_s: 180, hours_accepted: 0.2, last_frame_at: new Date(Date.now() - 72 * 1000).toISOString(), upload_state: "synced" },
    { member_id: "1", rig_id: "1", rig_name: "QA100 Rig A", name: "QA100 Rig A Host", host: true, status: "imaging", filter: "L", exposure_s: 180, hours_accepted: 0.4, last_frame_at: new Date(Date.now() - 40 * 1000).toISOString(), upload_state: "synced" },
  ],
  members: [
    { member_id: "1", frames_accepted: 5, frames_rejected: 0, accept_rate: 1, hours_uploaded: 0.6, hours_accepted: 0.6 },
  ],
  totals: {
    online: 1,
    array_size: 2,
    frames_received: 5,
    frames_accepted: 5,
    frames_rejected: 0,
    accept_rate: 1,
    integration_hours: 0.6,
    by_filter: { L: { integration_s: 2160, frames_accepted: 5, goal_hours: 6 } },
  },
  preview: { version: 4, age_s: 12, paused: false, updated_at: new Date().toISOString() },
  storage: { used_bytes: 260 * 1024 ** 2, free_bytes: 40 * 1024 ** 3, free_pct: 83, free_gb: 40, total_gb: 48 },
} : dashFixture() ? {
  party: { name: "Orion", target: "NGC 2244", live: true, status: "live", stack_id: "abc123" },
  live: true,
  array: [
    { member_id: "1", rig_id: "11", rig_name: "North pier", name: "Host", host: true, status: "imaging", filter: "L", exposure_s: 180, hours_accepted: 1.1, last_frame_at: new Date(Date.now() - 72 * 1000).toISOString(), upload_state: "synced", stack_weight_pct: 38.2, weight_breakdown: { noise: 1.02, sharpness: 0.97, overlap: 1 }, last_frame_received_at: new Date(Date.now() - 72 * 1000).toISOString(), frames_accepted: 8, frames_received: 9, health: "active", hfr_latest_px: 1.8, hfr_median_px: 1.9, hfr_latest_as: 2.4, hfr_median_as: 2.5 },
    { member_id: "1", rig_id: "12", rig_name: "Deck OSC", name: "Host", host: true, status: "imaging", filter: "OSC / no filter", exposure_s: 240, hours_accepted: 0.8, last_frame_at: new Date(Date.now() - 100 * 1000).toISOString(), upload_state: "synced", stack_weight_pct: 22.4, weight_breakdown: { noise: 0.91, sharpness: 1.04, overlap: 0.88 }, last_frame_received_at: new Date(Date.now() - 100 * 1000).toISOString(), frames_accepted: 4, frames_received: 4, health: "active", hfr_latest_px: 2.1, hfr_median_px: 2.0 },
    { member_id: "2", rig_id: "21", name: "East pier", host: false, status: "uploading", filter: "Ha", exposure_s: 300, hours_accepted: 0.33, last_frame_at: new Date(Date.now() - 40 * 1000).toISOString(), upload_state: "uploading", upload_progress: 40, queued_count: 1, stack_weight_pct: 18.6, weight_breakdown: { noise: 0.84, sharpness: 0.79, overlap: 0.95 }, last_frame_received_at: new Date(Date.now() - 40 * 1000).toISOString(), frames_accepted: 4, frames_received: 4, health: "active", hfr_latest_px: 1.6, hfr_median_px: 1.7 },
    { member_id: "3", rig_id: "31", name: "South pier", host: false, status: "idle", filter: "L", exposure_s: 180, hours_accepted: 0.5, last_frame_at: new Date(Date.now() - 40 * 60 * 1000).toISOString(), upload_state: "queued", queued_count: 2, stack_weight_pct: 20.8, weight_breakdown: { noise: 1.0, sharpness: 0.93, overlap: 1 }, last_frame_received_at: new Date(Date.now() - 40 * 60 * 1000).toISOString(), frames_accepted: 6, frames_received: 8, health: "idle", hfr_latest_px: 2.4, hfr_median_px: 2.2 },
    { member_id: "4", rig_id: "41", name: "West pier", host: false, status: "offline", filter: "OIII", exposure_s: null, hours_accepted: 0, upload_state: "failed", frames_accepted: 0, frames_received: 0, health: "idle" },
  ],
  members: [
    { member_id: "1", frames_accepted: 12, frames_received: 13, frames_rejected: 1, accept_rate: 0.92, hours_uploaded: 1.2, hours_accepted: 1.1 },
    { member_id: "2", frames_accepted: 4, frames_received: 4, frames_rejected: 0, accept_rate: 1, hours_uploaded: 0.4, hours_accepted: 0.33 },
    { member_id: "3", frames_accepted: 6, frames_received: 8, frames_rejected: 2, accept_rate: 0.75, hours_uploaded: 0.6, hours_accepted: 0.5 },
    { member_id: "4", frames_accepted: 0, frames_received: 0, frames_rejected: 0, accept_rate: null, hours_uploaded: 0, hours_accepted: 0 },
  ],
  totals: {
    online: 4,
    array_size: 5,
    frames_received: 25,
    frames_accepted: 22,
    frames_rejected: 3,
    accept_rate: 0.88,
    integration_hours: 1.93,
    by_filter: {
      L: { integration_s: 5400, frames_accepted: 16, goal_hours: 6 },
      "OSC / no filter": { integration_s: 2880, frames_accepted: 12, goal_hours: 3 },
      Ha: { integration_s: 1200, frames_accepted: 4 },
      OIII: { integration_s: 360, frames_accepted: 2 },
    },
  },
  preview: { version: 4, age_s: 12, paused: false, updated_at: new Date().toISOString() },
  subs: [
    { id: "n1", member: "1", rig: "11", filename: "north_0001.fits", stack_weight_pct: 19.1, weight_breakdown: { noise: 1.02, sharpness: 0.97, overlap: 1 } },
    { id: "n2", member: "1", rig: "11", filename: "north_0002.fits", stack_weight_pct: 19.1, weight_breakdown: { noise: 1.01, sharpness: 0.98, overlap: 1 } },
  ],
  filter_goals: [
    { rig_id: "11", member_id: "1", goals: { L: 4 } },
    { rig_id: "12", member_id: "1", goals: { "OSC / no filter": 3 } },
    { rig_id: "21", member_id: "2", goals: { L: 2 } },
  ],
  storage: { used_bytes: 8 * 1024 ** 3, free_bytes: 40 * 1024 ** 3, free_pct: 83, free_gb: 40, total_gb: 48 },
  rejections: [
    { member_id: "1", name: "North pier", file: "Light_trail.fits", reason: "trailed or elongated stars (eccentricity 0.72)", label: "trailed stars" },
    { member_id: "3", name: "South pier", file: "Light_few.fits", reason: "too few stars (4)", label: "too few stars" },
    { member_id: "3", name: "South pier", file: "Light_other.fits", reason: "this frame is of a different target", label: "different target" },
  ],
  last_rejection: { member_id: "3", name: "South pier", file: "Light_other.fits", reason: "this frame is of a different target", label: "different target" },
} : {
  party: { name: "Orion", target: "", live: true, status: "live", stack_id: "abc123" },
  live: true,
  array: [],
  members: [],
  totals: {
    online: 1,
    array_size: 1,
    frames_received: 1,
    frames_accepted: 1,
    frames_rejected: 0,
    accept_rate: 1,
    integration_hours: 0.5,
    by_filter: {},
  },
  preview: { version: 1, age_s: 1, paused: false },
  storage: null,
};

export class ApiError extends Error {
  status: number;
  constructor(message: string, status = 500) {
    super(message);
    this.status = status;
  }
}

const savedLook = {
  stretch: { strength: 1, black_point: 0, midtone: 0.5, saturation: 1.4 },
  gradient: { strength: 1, order: 2, method: "polynomial" },
  colorcal: { strength: 1, fallback: "star-average" },
  deconv: { strength: 0.6, iterations: 6, psf_px: 15 },
  star_reduction: { strength: 0.45 },
  noise: { strength: 0.25 },
  applied_version: 2,
  set_by: "1",
  preset: "custom",
};

let partyClosed = false;

export async function api(path: string, options: { method?: string } = {}) {
  const method = (options.method || "GET").toUpperCase();
  if (path.includes("/join") && method === "POST") {
    return { status: "active", role: "contributor" };
  }
  if (path.includes("/end") && method === "POST") {
    partyClosed = true;
    return { ...party().party, status: "closed", state: "ended", close_reason: "host", can_reopen: false };
  }
  if (path.includes("display-look") && (method === "PUT" || method === "POST")) {
    return {
      display_look: savedLook,
      preview_url: "/api/stacks/abc123/live/display.jpg?v=2",
      can_edit: role() === "host",
      chip: "Stretch set by host",
    };
  }
  if (path.includes("/timeline")) {
    if (!dashFixture() && !qaFixture()) return { empty: true, rigs: [], filters: [], frame_count: 0 };
    const start = Date.now() - 2.6 * 3600 * 1000;
    const frame = (id: string, rig: string, filter: string, offsetMin: number, exposure: number, rejected = false) => ({
      id, rig, rig_id: rig, filter, exposure_s: exposure, started_at: new Date(start + offsetMin * 60000).toISOString(), rejected, status: rejected ? "rejected" : "accepted",
    });
    if (qaFixture()) {
      return {
        empty: false,
        started_at: new Date(start).toISOString(),
        ended_at: new Date(start + 150 * 60000).toISOString(),
        filters: ["L"],
        frame_count: 5,
        rigs: [
          { id: "1", name: "QA100 Rig A", status: "imaging", frames: [frame("a", "QA100 Rig A", "L", 0, 180), frame("b", "QA100 Rig A", "L", 8, 180), frame("c", "QA100 Rig A", "L", 16, 180), frame("d", "QA100 Rig A", "L", 24, 180), frame("e", "QA100 Rig A", "L", 32, 180)], gaps: [], pauses: [] },
        ],
      };
    }
    return {
      empty: false,
      started_at: new Date(start).toISOString(),
      ended_at: new Date(start + 150 * 60000).toISOString(),
      filters: ["L", "Ha", "OSC"],
      frame_count: 8,
      rigs: [
        { id: "11", name: "North pier", status: "imaging", frames: [frame("a", "North pier", "L", 0, 180), frame("b", "North pier", "L", 8, 180), frame("c", "North pier", "L", 40, 180)], gaps: [{ started_at: new Date(start + 11 * 60000).toISOString(), ended_at: new Date(start + 40 * 60000).toISOString(), kind: "gap" }], pauses: [] },
        { id: "21", name: "East pier", status: "clouds", frames: [frame("d", "East pier", "Ha", 5, 300), frame("e", "East pier", "Ha", 20, 300, true)], gaps: [], pauses: [{ started_at: new Date(start + 30 * 60000).toISOString(), kind: "clouds", label: "Clouds" }] },
        { id: "12", name: "Deck OSC", status: "uploading", frames: [frame("f", "Deck OSC", "OSC", 2, 240), frame("g", "Deck OSC", "OSC", 12, 240), frame("h", "Deck OSC", "OSC", 22, 240)], gaps: [], pauses: [] },
      ],
    };
  }
  if (path.includes("/telemetry")) return telemetry();
  if (path.includes("/messages") || path.includes("/chat")) {
    if (method === "POST" && path.endsWith("/chat")) {
      return { id: 3, kind: "chat", body: "Sent", display_name: "You", user_id: 1, created_at: new Date().toISOString(), deleted: false };
    }
    return { messages: dashFixture() ? chatMessages() : [{ id: 1, kind: "chat", body: "First note", display_name: "Amy", user_id: 2, created_at: new Date().toISOString(), deleted: false }], can_post: true, max_length: 500, deleted_ids: [] };
  }
  if (path.startsWith("/api/me/subs")) return { subs: [] };
  if (path.startsWith("/api/me/notifications")) return { notifications: [] };
  if (path.includes("/calibration")) {
    if ((globalThis as { __STARPARTY_UNCALIBRATED?: string }).__STARPARTY_UNCALIBRATED === "1") {
      return { selections: [] };
    }
    return {
      selections: [
        { kind: "flat", filter: "", source: "auto", master: false, files: ["flat-1.fit", "flat-2.fit"], warnings: [], metadata: [{ exptime: 2, gain: 100, temp: -10 }] },
        { kind: "dark", filter: "", source: "auto", master: false, files: ["dark-1.fit"], warnings: [], metadata: [{ exptime: 180, gain: 100, temp: -10 }] },
        { kind: "bias", filter: "", source: "auto", master: false, files: ["bias-1.fit"], warnings: [], metadata: [{ exptime: 0, gain: 100, temp: -10 }] },
        { kind: "darkflat", filter: "", source: "auto", master: false, files: ["darkflat-1.fit"], warnings: [], metadata: [{ exptime: 2, gain: 100, temp: -10 }] },
      ],
    };
  }
  if (path.startsWith("/api/me/rigs") || path.includes("/rigs")) {
    return {
      rigs: [
        { id: 11, name: "Backyard rig", is_default: true, camera: { color: "osc", model: "ASI2600MC" }, filter: { model: "L" }, telescope: { model: "Newtonian 600" }, mount: { model: "AM5" } },
        { id: 12, name: "Deck OSC", camera: { color: "osc", model: "ASI2600MC" }, telescope: { model: "RedCat" } },
      ],
    };
  }
  if (path === "/api/me" || path.startsWith("/api/me?")) return { user: { id: 1, display_name: "Alex" }, stats: { sub_count: 12, exposure_s: 5400, target_count: 3 } };
  if (path.startsWith("/api/library")) {
    return {
      stacks: [
        { stack_id: "s1", party_id: 1, party_name: "Backyard M42 session", party_state: "ended", target: "M42 · Orion Nebula", date: "2026-12-18T04:10:00Z", subs: 42, integration_s: 3.2 * 3600, rigs: 1, rig_names: qaFixture() ? ["QA100 Rig A", "QA100_Rig_A"] : ["North pier", "Deck OSC", "East pier"], thumb_url: picture() || null, share_url: "/api/stacks/s1/share.jpg" },
        { stack_id: "s2", party_id: 2, party_name: "Andromeda deck", party_state: "ended", target: "M31 · Andromeda Galaxy", date: "2026-12-16T03:40:00Z", subs: 28, integration_s: 2.1 * 3600, rigs: 2, rig_names: ["Deck OSC", "East pier"], thumb_url: picture() || null, share_url: "/api/stacks/s2/share.jpg" },
      ],
      masters: [
        { kind: "flat", rig: "Backyard rig", stack_id: "s1", party_id: 1, party_name: "Backyard M42 session", date: "2026-12-18T04:10:00Z", frames: 20, exptime_s: 2, notes: [], thumb_url: picture() || null },
        { kind: "darkflat", rig: "Backyard rig", stack_id: "s1", party_id: 1, party_name: "Backyard M42 session", date: "2026-12-18T04:10:00Z", frames: 20, exptime_s: 2, notes: [], thumb_url: picture() || null },
      ],
      target_masters: [],
    };
  }
  if (path.startsWith("/api/parties/discover")) {
    return { parties: phoneParties().filter((party) => !party.is_member), has_location: true, has_rig: true, signed_in: true };
  }
  if (path.startsWith("/api/parties?") || path === "/api/parties") return { parties: phoneParties() };
  if (path.includes("/parties/")) {
    const body = party();
    if (partyClosed) {
      body.party = { ...body.party, status: "closed", state: "ended", close_reason: "host" } as typeof body.party & { close_reason: string };
    }
    return body;
  }
  return {};
}

export async function getServer() {
  return "";
}

export async function getToken() {
  return "phone-shot";
}

export function fetchCredentials() {
  return {};
}

export const FETCH_CREDENTIALS = {};
export const PERMANENT_SERVER = "";
export function defaultServer() { return ""; }
export async function getPairedAsiair() { return null; }
export async function setPairedAsiair() {}
export async function getAsiairDrive() { return null; }
export async function setAsiairDrive() {}
export async function getAsiairFolder() { return null; }
export async function setAsiairFolder() {}
export async function getAsiairSeen() { return [] as string[]; }
export async function setAsiairSeen() {}
export async function setServer() {}
export async function setToken() {}
export async function uploadFits() { return {}; }

export function isSameOriginWeb() {
  return true;
}

// Home + Login sign-out clears web session storage through these; the harness has no browser storage.
export function clearTokenPersistence() {}
export function setTokenPersistence(_remember: boolean) {}
