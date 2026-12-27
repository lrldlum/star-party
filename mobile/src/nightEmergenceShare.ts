// Native Save / Share for the Night Emergence clip. Web uses nightEmergenceShare.web.ts.
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { getServer, getToken } from "./api";
import { nightEmergenceFileName, type NightEmergenceStatus } from "./nightEmergence";

export async function saveOrShareNightEmergence(status: NightEmergenceStatus, target?: string | null, share = true) {
  if (!status.download_url) throw new Error("Night Emergence is not ready yet.");
  const name = nightEmergenceFileName(target, status.format);
  const server = await getServer();
  const dest = new File(Paths.cache, name);
  if (dest.exists) dest.delete();
  const token = await getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  const saved = await File.downloadFileAsync(server + status.download_url, dest, { headers });
  const mime = status.media_type || "video/mp4";
  if (await Sharing.isAvailableAsync()) {
    await Sharing.shareAsync(saved.uri, { mimeType: mime, dialogTitle: share ? "Share Night Emergence" : "Save Night Emergence" });
  }
}
