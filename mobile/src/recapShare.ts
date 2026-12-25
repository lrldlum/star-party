// Native Save / Share for the party recap PNG. Web uses recapShare.web.ts.
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { fetchCredentials, getServer, getToken } from "./api";

export function recapPngPath(partyId: string | number) {
  return `/api/parties/${encodeURIComponent(String(partyId))}/recap.png`;
}

export function recapFileName(partyId: string | number, target?: string | null) {
  const safe = String(target || "party").replace(/[^A-Za-z0-9+._-]+/g, "_").replace(/^_+|_+$/g, "") || "party";
  return `star-party-${partyId}-${safe}-recap.png`;
}

async function recapHeaders() {
  const headers = new Headers();
  const token = await getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return headers;
}

export async function fetchRecapBlob(partyId: string | number): Promise<Blob> {
  const server = await getServer();
  const response = await fetch(server + recapPngPath(partyId), { ...fetchCredentials(), headers: await recapHeaders() });
  if (!response.ok) {
    let detail = "The recap card is not ready yet.";
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch { /* PNG errors stay as the fallback line */ }
    throw new Error(detail);
  }
  return response.blob();
}

export async function fetchRecapObjectUrl(partyId: string | number): Promise<string> {
  const blob = await fetchRecapBlob(partyId);
  return URL.createObjectURL(blob);
}

export async function saveOrShareRecap(partyId: string | number, target?: string | null, share = true) {
  const name = recapFileName(partyId, target);
  const server = await getServer();
  const dest = new File(Paths.cache, name);
  if (dest.exists) dest.delete();
  const token = await getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  const saved = await File.downloadFileAsync(server + recapPngPath(partyId), dest, { headers });
  if (await Sharing.isAvailableAsync()) {
    await Sharing.shareAsync(saved.uri, { mimeType: "image/png", dialogTitle: share ? "Share recap card" : "Save recap card", UTI: "public.png" });
  }
}
