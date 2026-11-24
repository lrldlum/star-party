// Live view: the party's running stack. The server re-renders the preview after every accepted sub and
// the URL carries the stack version, so each new sub shows up as a new image. The last frame stays on
// screen while the next one loads (no blank flashes); with no image yet, say what is happening.
import { activateKeepAwakeAsync, deactivateKeepAwake } from "expo-keep-awake";
import { useEffect, useState } from "react";
import { Image, Pressable, Text, View } from "react-native";
import { FullscreenLive } from "./FullscreenLive";
import { fullIsCurrent } from "./zoom";
import { activityLines } from "./asiair/job";
import { asiair, useAsiair } from "./asiair/rn/controller";
import { diag } from "./diag";
import { colors } from "./theme";

const time = (ms: number | null) => (ms ? new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" }) : "not yet");

export function LivePreview({ stack, server, partyId, width, title = "" }: { stack: any; server: string; partyId: string; width: number; title?: string }) {
  const [full, setFull] = useState(false);
  const s = useAsiair();
  const uri = stack?.preview_url ? server + stack.preview_url : null;
  const [shown, setShown] = useState<string | null>(null);
  const [shownAt, setShownAt] = useState<number | null>(null);
  const job = s.job && s.job.partyId === String(partyId) ? s.job : null;
  const received = stack?.received_count ?? stack?.accepted_count ?? 0;
  const accepted = stack?.accepted_count ?? 0;
  const cal = stack?.calibration_frames || {};
  const calText = Object.entries(cal).map(([k, n]) => `${n} ${k}`).join(", ");

  let empty = "Waiting for the first sub. Use Upload from ASIAIR to start the live stack.";
  if (received > 0) empty = `Stacking first subs… (${received} received)`;
  else if (job && s.progress && !s.progress.done) {
    const now = activityLines(s.transfer, s.upload);
    empty = `Your lights go first · ${s.progress.label}${now.length ? `\n${now.join("\n")}` : ""}`;
  } else if (s.watch?.status === "watching" && s.watch.partyId === String(partyId)) empty = "Watching the ASIAIR for the first new sub…";

  return (
    <View>
      <Pressable onPress={() => shown && setFull(true)} disabled={!shown} accessibilityRole="imagebutton" accessibilityLabel="Open the live view fullscreen" testID="live-open-fullscreen">
      <View style={{ width, height: Math.round(width * 0.66), borderRadius: 12, backgroundColor: "#03080d", overflow: "hidden", alignItems: "center", justifyContent: "center", marginTop: 12 }}>
        {shown ? <Image source={{ uri: shown }} style={{ position: "absolute", width, height: "100%" }} resizeMode="contain" testID="live-preview" /> : null}
        {uri && uri !== shown ? (
          <Image key={uri} source={{ uri }} style={{ position: "absolute", width, height: "100%", opacity: shown ? 0 : 1 }} resizeMode="contain"
            onLoad={() => {
              if (!shown) diag("first_preview_seen", { jobId: job?.id, partyId: String(partyId), version: Number((uri.match(/[?&]v=(\d+)/) || [])[1]) || null, accepted });
              setShown(uri); setShownAt(Date.now());
            }} />
        ) : null}
        {!uri && !shown ? <Text style={{ color: colors.muted, textAlign: "center", padding: 24 }} testID="live-empty">{empty}</Text> : null}
      </View>
      </Pressable>
      <FullscreenLive visible={full} onClose={() => setFull(false)} uri={uri ?? shown} title={title} subs={accepted}
        fullUri={stack?.full_url ? server + stack.full_url : null} fullCurrent={fullIsCurrent(stack?.full_subs, stack?.preview_subs)} />
      <Text style={{ color: colors.muted, marginTop: 8 }} testID="live-counts">
        {accepted} stacked · {received} received{stack?.rejected_count ? ` · ${stack.rejected_count} rejected` : ""}{calText ? ` · calibration: ${calText}` : ""}
        {shown ? ` · v${(shown.match(/[?&]v=(\d+)/) || [])[1] ?? "?"} at ${time(shownAt)}` : ""}
      </Text>
    </View>
  );
}

/** "Watching for new subs" status with Pause/Resume and Stop; keeps the screen awake while watching. */
export function WatchCard({ partyId }: { partyId: string }) {
  const s = useAsiair();
  const w = s.watch && s.watch.partyId === String(partyId) ? s.watch : null;
  const watching = w?.status === "watching";
  useEffect(() => {
    if (!watching) return;
    // Keep-awake is a nicety: it must never throw into the party screen.
    try { activateKeepAwakeAsync("star-party-watch").catch(() => {}); } catch { /* unavailable */ }
    return () => { try { deactivateKeepAwake("star-party-watch").catch?.(() => {}); } catch { /* unavailable */ } };
  }, [watching]);
  if (!w || w.status === "stopped") return null;
  return (
    <View style={{ borderWidth: 1, borderColor: watching ? colors.teal : colors.line, borderRadius: 12, padding: 12, marginTop: 12, marginBottom: 4, gap: 4 }} testID="watch-card">
      <Text style={{ color: colors.ink, fontWeight: "700" }} testID="watch-status">
        {watching ? "Watching for new subs" : "Watch paused"} · last check {time(w.lastCheckAt)} · {w.found} found
      </Text>
      <Text style={{ color: colors.muted, fontSize: 12 }}>
        Only subs the ASIAIR saves after {time(w.goLiveAt)} are sent. iPhone pauses this when the app is in the background; it catches up when you come back. The screen stays on while watching.
      </Text>
      {w.lastError ? <Text style={{ color: colors.rose, fontSize: 12 }}>{w.lastError}</Text> : null}
      <View style={{ flexDirection: "row", gap: 16, marginTop: 4 }}>
        <Pressable onPress={() => (watching ? asiair.pauseWatch() : asiair.resumeWatch())} testID="watch-toggle" accessibilityRole="button">
          <Text style={{ color: colors.teal, fontWeight: "700" }}>{watching ? "Pause" : "Resume"}</Text>
        </Pressable>
        <Pressable onPress={() => asiair.stopWatch()} testID="watch-stop" accessibilityRole="button">
          <Text style={{ color: colors.rose, fontWeight: "700" }}>Stop</Text>
        </Pressable>
      </View>
    </View>
  );
}
