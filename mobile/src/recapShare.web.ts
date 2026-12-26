// Web Save / Share for the party recap PNG. Native uses recapShare.ts.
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
  const blob = await fetchRecapBlob(partyId);
  const BrowserFile = (globalThis as unknown as { File?: typeof File }).File;
  const file = BrowserFile ? new BrowserFile([blob], name, { type: "image/png" }) : null;
  const nav = typeof navigator !== "undefined" ? navigator : null;
  if (share && file && nav && typeof nav.share === "function" && typeof nav.canShare === "function" && nav.canShare({ files: [file] })) {
    await nav.share({ files: [file], title: "Star Party recap" });
    return;
  }
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
