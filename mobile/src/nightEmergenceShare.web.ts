// Web Save / Share for the Night Emergence clip. Native uses nightEmergenceShare.ts.
import { fetchNightEmergenceBlob, nightEmergenceFileName, type NightEmergenceStatus } from "./nightEmergence";

export async function saveOrShareNightEmergence(status: NightEmergenceStatus, target?: string | null, share = true) {
  if (!status.download_url) throw new Error("Night Emergence is not ready yet.");
  const name = nightEmergenceFileName(target, status.format);
  const blob = await fetchNightEmergenceBlob(status.download_url);
  const BrowserFile = (globalThis as unknown as { File?: typeof File }).File;
  const file = BrowserFile ? new BrowserFile([blob], name, { type: status.media_type || blob.type || "video/mp4" }) : null;
  const nav = typeof navigator !== "undefined" ? navigator : null;
  if (share && file && nav && typeof nav.share === "function" && typeof nav.canShare === "function" && nav.canShare({ files: [file] })) {
    await nav.share({ files: [file], title: "Star Party Night Emergence" });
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
