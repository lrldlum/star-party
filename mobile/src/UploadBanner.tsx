// Upload progress bar docked below the root stack while a wizard upload runs (or just finished).
// Rendered in normal flex flow (never overlaid) so screen content like WatchCard is never covered.
import { usePathname, useRouter } from "expo-router";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { activityLines } from "./asiair/job";
import { asiair, useAsiair } from "./asiair/rn/controller";
import { colors } from "./theme";

export function uploadBannerDockPaddingBottom(insetBottom: number): number {
  return Math.max(10, Math.round(insetBottom) + 6);
}

export function UploadBanner() {
  const s = useAsiair();
  const router = useRouter();
  const path = usePathname();
  const insets = useSafeAreaInsets();
  const job = s.job;
  const p = s.progress;
  if (!job || !p || path.startsWith("/asiair/transfer")) return null;
  const tone = p.failed ? colors.rose : p.done ? colors.teal : colors.amber;
  return (
    <View style={[styles.wrap, { paddingBottom: uploadBannerDockPaddingBottom(insets.bottom) }]} testID="upload-banner-dock">
      <View style={[styles.pill, { borderColor: tone }]} accessibilityRole="summary" accessibilityLabel={`Upload ${p.percent} percent. ${p.label}`} testID="upload-banner">
        <Pressable style={{ flex: 1 }} onPress={() => router.push("/asiair/transfer")}>
          <Text style={styles.title} numberOfLines={1}>{p.done ? (s.watch?.status === "watching" ? "Watching for new subs" : "Upload finished") : job.phase === "paused" ? "Upload paused" : "Uploading to the party"} · {p.percent}%</Text>
          <Text style={styles.sub} numberOfLines={1}>{p.label}</Text>
          {p.calibration ? <Text style={styles.sub} numberOfLines={1} testID="calibration-status">{p.calibration}</Text> : null}
          {!p.done ? activityLines(s.transfer, s.upload).map((l) => <Text key={l.slice(0, 9)} style={styles.sub} numberOfLines={1} testID="upload-activity">{l}</Text>) : null}
          <View style={styles.bar}><View style={[styles.fill, { width: `${p.percent}%`, backgroundColor: tone }]} /></View>
        </Pressable>
        <View style={styles.actions}>
          <Pressable onPress={() => router.push({ pathname: "/party/[id]", params: { id: job.partyId } })} hitSlop={8}>
            <Text style={styles.link}>Live view</Text>
          </Pressable>
          {p.failed || job.phase === "paused" ? (
            <Pressable onPress={() => asiair.retryJob()} hitSlop={8}><Text style={[styles.link, { color: colors.rose }]}>Retry</Text></Pressable>
          ) : null}
          {!p.done ? <Pressable onPress={() => asiair.cancelJob()} hitSlop={8} testID="cancel-upload"><Text style={[styles.link, { color: colors.muted }]}>Cancel</Text></Pressable> : null}
          {p.done && s.watch?.status !== "watching" ? <Pressable onPress={() => asiair.dismissJob()} hitSlop={8}><Text style={styles.link}>Dismiss</Text></Pressable> : null}
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    backgroundColor: colors.bg,
    borderTopWidth: 1,
    borderTopColor: colors.line,
    paddingHorizontal: 12,
    paddingTop: 8,
    alignItems: "stretch",
  },
  pill: { flexDirection: "row", alignItems: "center", gap: 10, backgroundColor: "#0b1621", borderWidth: 1, borderRadius: 18, paddingHorizontal: 14, paddingVertical: 10 },
  title: { color: colors.ink, fontWeight: "700" },
  sub: { color: colors.muted, fontSize: 12, marginTop: 2 },
  bar: { height: 4, backgroundColor: "#16283a", borderRadius: 2, marginTop: 6, overflow: "hidden" },
  fill: { height: 4 },
  actions: { gap: 6, alignItems: "flex-end" },
  link: { color: colors.teal, fontWeight: "600" },
});
