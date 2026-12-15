type Role = "host" | "guest";

function role(): Role {
  const value = (globalThis as { __STARPARTY_TEST_ROLE?: string }).__STARPARTY_TEST_ROLE;
  return value === "guest" ? "guest" : "host";
}

const party = () => ({
  party: {
    id: 1,
    name: "Orion",
    status: "live",
    state: "active",
    is_host: role() === "host",
    my_role: role() === "host" ? "host" : "contributor",
    stack: {
      engine_stack_id: "abc123",
      frame_warnings: [{ code: "coordinates_missing" }],
      display_look: null,
    },
  },
});

const telemetry = {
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
  if (path.includes("/telemetry")) return telemetry;
  if (path.includes("/chat")) return { messages: [{ id: 1, body: "First note", display_name: "Amy" }] };
  if (path.includes("/rigs")) return { rigs: [] };
  if (path.includes("/parties/")) {
    const body = party();
    if (partyClosed) {
      body.party = { ...body.party, status: "closed", state: "ended", close_reason: "host" };
    }
    return body;
  }
  return {};
}

export async function getServer() {
  return "";
}

export async function getToken() {
  return "";
}

export function fetchCredentials() {
  return {};
}

export function isSameOriginWeb() {
  return true;
}
