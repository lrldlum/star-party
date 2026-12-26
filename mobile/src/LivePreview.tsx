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
import { colors, font, glassCard } from "./theme";
import { CanvasTintToggle, useNightMode } from "./NightMode";
import { LiveAnnotationsOverlay, LiveAnnotationsToggle, useLiveLabels } from "./LiveAnnotationsOverlay";
import { stackIdFrom } from "./liveAnnotations";
import { recalibrationOffer, skippedCalibrationLines } from "./calibrationStatus";
import { livePreviewUri } from "./progressiveTiles";

const time = (ms: number | null) => (ms ? new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" }) : "not yet");

export function LivePreview({ stack, server, partyId, width, title = "" }: { stack: any; server: string; partyId: string; width: number; title?: string }) {
  const [full, setFull] = useState(false);
  const s = useAsiair();
  const { night } = useNightMode();
  const [showLabels, toggleLabels] = useLiveLabels(false);
  const annotationStackId = stackIdFrom(stack);
  const uri = livePreviewUri(stack, server);
  const [shown, setShown] = useState<string | null>(null);
  const [shownAt, setShownAt] = useState<number | null>(null);
  const job = s.job && s.job.partyId === String(partyId) ? s.job : null;
  const received = stack?.received_count ?? stack?.accepted_count ?? 0;
  const accepted = stack?.accepted_count ?? 0;
  const cal = stack?.calibration_frames || {};
  const calText = Object.entries(cal).map(([k, n]) => `${n} ${k}`).join(", ");
  const skipped = skippedCalibrationLines(stack?.calibration_state, stack?.me ?? null);
  const cleared = stack?.calibration_state?.frames_cleared ? recalibrationOffer(stack.calibration_state, stack?.me ?? null).text : null;

  let empty = "Waiting for the first sub. Start imaging on your rig first, then collect images from your rig.";
  if (received > 0) empty = `Stacking first subs… (${received} received)`;
  else if (job && s.progress && !s.progress.done) {
    const now = activityLines(s.transfer, s.upload);
    empty = `Your lights go first · ${s.progress.label}${now.length ? `\n${now.join("\n")}` : ""}`;
  } else if (s.watch?.status === "watching" && s.watch.partyId === String(partyId)) empty = "Watching the ASIAIR for the first new sub…";

  return (
    <View>
      <Pressable onPress={() => shown && setFull(true)} disabled={!shown} accessibilityRole="imagebutton" accessibilityLabel="Open the live view fullscreen" testID="live-open-fullscreen">
      <View style={{ width, height: Math.round(width * 0.66), borderRadius: 12, backgroundColor: "#080C16", overflow: "hidden", alignItems: "center", justifyContent: "center", marginTop: 12 }}>
        {shown ? <Image source={{ uri: shown }} style={{ position: "absolute", width, height: "100%" }} resizeMode="contain" testID="live-preview" /> : null}
        {uri && uri !== shown ? (
          <Image key={uri} source={{ uri }} style={{ position: "absolute", width, height: "100%", opacity: shown ? 0 : 1 }} resizeMode="contain"
            onLoad={() => {
              if (!shown) diag("first_preview_seen", { jobId: job?.id, partyId: String(partyId), version: Number((uri.match(/[?&]v=(\d+)/) || [])[1]) || null, accepted });
              setShown(uri); setShownAt(Date.now());
            }} />
        ) : null}
        {!uri && !shown ? <Text style={{ fontFamily: font.r, color: colors.muted, textAlign: "center", padding: 24 }} testID="live-empty">{empty}</Text> : null}
        {shown ? <LiveAnnotationsOverlay stackId={annotationStackId} enabled={showLabels} night={night} width={width} height={Math.round(width * 0.66)} /> : null}
      </View>
      </Pressable>
      <FullscreenLive visible={full} onClose={() => setFull(false)} uri={uri ?? shown} title={title} subs={accepted}
        fullUri={stack?.full_url ? server + stack.full_url : null} fullCurrent={fullIsCurrent(stack?.full_subs, stack?.preview_subs)}
        tileMeta={stack?.tiles ?? null} server={server} stackId={annotationStackId} />
      <View style={{ flexDirection: "row", gap: 8, alignItems: "center", marginTop: 8 }}>
        <LiveAnnotationsToggle enabled={showLabels} onToggle={toggleLabels} night={night} compact />
        <CanvasTintToggle />
      </View>
      <Text style={{ fontFamily: font.r, color: colors.muted, marginTop: 8 }} testID="live-counts">
        {accepted} stacked · {received} received{stack?.rejected_count ? ` · ${stack.rejected_count} rejected` : ""}{calText ? ` · calibration: ${calText}` : ""}
        {shown ? ` · v${(shown.match(/[?&]v=(\d+)/) || [])[1] ?? "?"} at ${time(shownAt)}` : ""}
      </Text>
      {cleared ? <Text style={{ fontFamily: font.r, color: colors.muted, fontSize: 12.5, marginTop: 4 }} testID="frames-cleared">{cleared}</Text> : null}
      {skipped.map((t) => <Text key={t} style={{ fontFamily: font.r, color: colors.warn, fontSize: 12.5, marginTop: 4 }} testID="cal-skipped">{t}</Text>)}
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
    <View style={[glassCard, { borderRadius: 16, paddingVertical: 12, paddingHorizontal: 14, gap: 6 }, watching && { borderColor: "rgba(61,130,115,0.35)" }]} testID="watch-card">
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: watching ? colors.acc : colors.ink3 }} />
        <Text style={{ color: colors.ink, fontSize: 15, fontFamily: font.b, flex: 1 }} testID="watch-status">{watching ? "Watching for new subs" : "Watch paused"}</Text>
        <Text style={{ color: colors.ink3, fontSize: 13, fontFamily: font.m }}>{w.found} found</Text>
      </View>
      <Text style={{ color: colors.ink2, fontSize: 12.5, fontFamily: font.r }}>Checked {time(w.lastCheckAt)} · sends subs saved after {time(w.goLiveAt)}</Text>
      <Text style={{ color: colors.ink3, fontSize: 11.5, fontFamily: font.r }}>Pauses in the background; catches up when you return. The screen stays on while watching.</Text>
      {w.lastError ? <Text style={{ color: colors.err, fontSize: 12, fontFamily: font.sb }}>{w.lastError}</Text> : null}
      <View style={{ flexDirection: "row", gap: 10, marginTop: 4 }}>
        <Pressable onPress={() => (watching ? asiair.pauseWatch() : asiair.resumeWatch())} testID="watch-toggle" accessibilityRole="button"
          style={{ height: 34, borderRadius: 17, borderWidth: 1, borderColor: colors.acc, paddingHorizontal: 16, justifyContent: "center" }}>
          <Text style={{ color: colors.acc, fontSize: 14, fontFamily: font.b }}>{watching ? "Pause" : "Resume"}</Text>
        </Pressable>
        <Pressable onPress={() => asiair.stopWatch()} testID="watch-stop" accessibilityRole="button"
          style={{ height: 34, borderRadius: 17, borderWidth: 1, borderColor: colors.errLine, paddingHorizontal: 16, justifyContent: "center" }}>
          <Text style={{ color: colors.err, fontSize: 14, fontFamily: font.b }}>Stop</Text>
        </Pressable>
      </View>
    </View>
  );
}
