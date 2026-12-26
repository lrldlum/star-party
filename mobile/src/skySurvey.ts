// Load a DSS/HiPS cutout through the Star Party API. Failures return null so the
// Sky view keeps its dark starfield (offline, tests, survey outage).
import { fetchCredentials, getServer, getToken } from "./api";
import { surveyRequest } from "./sky";

export async function fetchSurveyDataUrl(
  ra: number, dec: number, fovDeg: number, width: number, height: number, path = "/api/sky/survey",
): Promise<string | null> {
  try {
    const server = await getServer();
    const token = await getToken();
    const headers = new Headers();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const response = await fetch(server + surveyRequest(ra, dec, fovDeg, width, height, path), {
      ...fetchCredentials(),
      headers,
    });
    if (!response.ok) return null;
    const type = response.headers.get("content-type") || "";
    if (!type.includes("image/")) return null;
    const buf = await response.arrayBuffer();
    if (!buf.byteLength) return null;
    const bytes = new Uint8Array(buf);
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    const b64 = typeof btoa === "function" ? btoa(binary) : Buffer.from(bytes).toString("base64");
    return `data:image/jpeg;base64,${b64}`;
  } catch {
    return null;
  }
}
