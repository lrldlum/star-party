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

export async function api(path: string) {
  if (path.includes("/telemetry")) return telemetry;
  if (path.includes("/chat")) return { messages: [{ id: 1, body: "First note", display_name: "Amy" }] };
  if (path.includes("/rigs")) return { rigs: [] };
  if (path.includes("/parties/")) return party();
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
