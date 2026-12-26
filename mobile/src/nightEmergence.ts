// One-click Night Emergence export: start the render, poll until ready, then download or share.
import { fetchCredentials, getServer, getToken } from "./api";

export type NightEmergenceStatus = {
  state: string;
  progress: number;
  ready: boolean;
  format?: string | null;
  media_type?: string | null;
  filename?: string | null;
  duration_s?: number;
  keyframes?: number;
  error?: string | null;
  download_url?: string | null;
  status_url?: string | null;
};

export function nightEmergencePath(opts: { partyId?: string | number | null; stackId?: string | null }) {
  if (opts.partyId != null && String(opts.partyId) !== "") {
    return `/api/parties/${encodeURIComponent(String(opts.partyId))}/timelapse`;
  }
  if (opts.stackId) {
    return `/api/stacks/${encodeURIComponent(String(opts.stackId))}/timelapse`;
  }
  throw new Error("Night Emergence needs a party or a stack.");
}

export function nightEmergenceFileName(target?: string | null, format?: string | null) {
  const safe = String(target || "party").replace(/[^A-Za-z0-9+._-]+/g, "_").replace(/^_+|_+$/g, "") || "party";
  const ext = String(format || "mp4").replace(/[^A-Za-z0-9]+/g, "") || "mp4";
  return `star-party-${safe}-night-emergence.${ext}`;
}

async function authHeaders() {
  const headers = new Headers();
  const token = await getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return headers;
}

async function readStatus(path: string, method: "GET" | "POST"): Promise<NightEmergenceStatus> {
  const server = await getServer();
  const response = await fetch(server + path, { method, ...fetchCredentials(), headers: await authHeaders() });
  if (!response.ok) {
    let detail = "Could not export Night Emergence.";
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch { /* keep the fallback line */ }
    throw new Error(detail);
  }
  return response.json();
}

export async function fetchNightEmergenceStatus(opts: { partyId?: string | number | null; stackId?: string | null }) {
  return readStatus(nightEmergencePath(opts), "GET");
}

export async function startNightEmergence(opts: { partyId?: string | number | null; stackId?: string | null }) {
  return readStatus(nightEmergencePath(opts), "POST");
}

export async function waitForNightEmergence(
  opts: { partyId?: string | number | null; stackId?: string | null },
  onProgress?: (status: NightEmergenceStatus) => void,
  timeoutMs = 120000,
) {
  const started = Date.now();
  let status = await fetchNightEmergenceStatus(opts);
  onProgress?.(status);
  while (!status.ready && status.state !== "error" && Date.now() - started < timeoutMs) {
    await new Promise((resolve) => setTimeout(resolve, 400));
    status = await fetchNightEmergenceStatus(opts);
    onProgress?.(status);
  }
  if (status.state === "error") throw new Error(status.error || "Night Emergence export failed.");
  if (!status.ready) throw new Error("Night Emergence is still rendering.");
  return status;
}

export async function fetchNightEmergenceBlob(downloadUrl: string): Promise<Blob> {
  const server = await getServer();
  const response = await fetch(server + downloadUrl, { ...fetchCredentials(), headers: await authHeaders() });
  if (!response.ok) throw new Error("Night Emergence is not ready yet.");
  return response.blob();
}
