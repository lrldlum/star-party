// v5 UploadStrip (GDL A5): a 50 pt single-line strip + 3 pt progress bar, always in normal flex flow (never overlaid).
//  - On the job's own party route the root dock renders nothing; the party screen puts <UploadStrip/> at the top of
//    its chat pane (between image and chat in portrait, top of the sidebar in landscape). No redundant "Live view".
//  - Everywhere else the root dock below the Stack shows the same strip; tapping its title opens the party.
// Safe areas (QA P2-M3): left/right insets are padded so nothing sits under the notch in landscape.
import { usePathname, useRouter } from "expo-router";
import { Pressable, Text, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { asiair, useAsiair } from "./asiair/rn/controller";
import { colors, font } from "./theme";
import { rootStripHidden, uploadStripModel } from "./uploadStrip";
import { Icon } from "./v5/ui";
import { themedSheet } from "./themedStyles";

export function uploadBannerDockPaddingBottom(insetBottom: number): number {
  return Math.max(10, Math.round(insetBottom) + 6);
}

function toneColor(tone: "pri" | "warn" | "err" | "acc"): string {
  return { pri: colors.pri, warn: colors.warn, err: colors.err, acc: colors.acc }[tone];
}

export function UploadStrip({ partyId, padLeft = 14, padRight = 12, onChevron, onTitle, testID = "upload-strip" }: {
  partyId?: string; padLeft?: number; padRight?: number; onChevron?: () => void; onTitle?: () => void; testID?: string;
}) {
  const s = useAsiair();
  const router = useRouter();
  const win = useWindowDimensions();
  const job = s.job && (!partyId || s.job.partyId === String(partyId)) ? s.job : null;
  const watch = s.watch && job && s.watch.partyId === job.partyId ? s.watch : null;
  const m = uploadStripModel(job, s.progress as any, watch as any, win.width);
  if (!job || !m) return null;
  const tone = toneColor(m.tone);
  const pct = Math.max(0, Math.min(100, s.progress?.percent ?? 0));
  return (
    <View style={[st.strip, { height: m.height }]} testID={testID} accessibilityRole="summary" accessibilityLabel={`${m.lead}${m.percent}. ${m.sub}`}>
      <View style={[st.row, { paddingLeft: padLeft, paddingRight: padRight }]}>
      <Pressable style={st.body} onPress={() => (onTitle ? onTitle() : router.push("/asiair/transfer"))} testID="upload-strip-body">
        {m.height === 50 ? (
          <View style={[st.lead, { backgroundColor: m.tone === "pri" ? colors.accBg : colors.surf3 }]}>
            <Icon name={m.state === "failed" ? "alertc" : m.state === "paused" ? "pause" : "upload"} size={16} color={tone} />
          </View>
        ) : null}
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={[st.title, m.state === "watching" && { color: colors.acc }]} numberOfLines={1} testID="upload-strip-title">
            {m.lead}{m.percent ? <Text style={{ color: tone }}>{m.percent}</Text> : null}
          </Text>
          {m.height === 50 ? (
            <Text style={st.sub} numberOfLines={1} testID="upload-strip-sub">
              {m.sub}{m.watching ? <Text style={{ color: colors.acc }}> · ● Watching</Text> : null}
            </Text>
          ) : (
            <Text style={st.sub} numberOfLines={1}>{m.sub}</Text>
          )}
        </View>
      </Pressable>
      {m.retry ? (
        <Pressable onPress={() => asiair.retryJob()} style={[st.retry, { borderColor: tone }]} hitSlop={6} testID="upload-strip-retry" accessibilityRole="button">
          <Text style={[st.retryText, { color: tone }]}>Retry</Text>
        </Pressable>
      ) : m.state === "finished" ? (
        <Pressable onPress={() => asiair.dismissJob()} style={st.circle} hitSlop={6} accessibilityRole="button" accessibilityLabel="Dismiss" testID="upload-strip-dismiss">
          <Icon name="x" size={14} color={colors.ink2} />
        </Pressable>
      ) : onChevron ? (
        <Pressable onPress={onChevron} style={st.circle} hitSlop={6} accessibilityRole="button" accessibilityLabel="Upload details" testID="upload-strip-more">
          <Icon name="chevu" size={16} color={colors.ink2} />
        </Pressable>
      ) : null}
      </View>
      {m.state !== "watching" && m.state !== "finished" ? (
        <View style={st.track} pointerEvents="none"><View style={[st.fill, { width: `${pct}%`, backgroundColor: tone }]} /></View>
      ) : null}
    </View>
  );
}

export function UploadBanner() {
  const s = useAsiair();
  const router = useRouter();
  const path = usePathname();
  const insets = useSafeAreaInsets();
  const job = s.job;
  if (!job || !s.progress || rootStripHidden(path, job.partyId)) return null;
  return (
    <View style={[st.dock, { paddingBottom: uploadBannerDockPaddingBottom(insets.bottom), paddingLeft: insets.left, paddingRight: insets.right }]} testID="upload-banner-dock">
      <View testID="upload-banner">
        <UploadStrip
          padLeft={14}
          padRight={12}
          onTitle={() => router.push({ pathname: "/party/[id]", params: { id: job.partyId } })}
          onChevron={() => router.push("/asiair/transfer")}
        />
      </View>
    </View>
  );
}

const st = themedSheet(() => ({
  dock: { backgroundColor: colors.surf2, borderTopWidth: 1, borderTopColor: colors.line },
  strip: { backgroundColor: colors.surf2, borderBottomWidth: 1, borderBottomColor: colors.line, overflow: "hidden" },
  row: { flex: 1, flexDirection: "row", alignItems: "center", gap: 10 },
  body: { flex: 1, minWidth: 0, flexDirection: "row", alignItems: "center", gap: 10 },
  lead: { width: 28, height: 28, borderRadius: 14, alignItems: "center", justifyContent: "center" },
  title: { color: colors.ink, fontSize: 13.5, fontFamily: font.b },
  sub: { color: colors.ink3, fontSize: 11.5, fontFamily: font.r, marginTop: 1 },
  circle: { width: 32, height: 32, borderRadius: 16, borderWidth: 1, borderColor: colors.line2, alignItems: "center", justifyContent: "center", flexShrink: 0 },
  retry: { height: 28, borderRadius: 14, borderWidth: 1, paddingHorizontal: 12, alignItems: "center", justifyContent: "center", flexShrink: 0 },
  retryText: { fontSize: 12.5, fontFamily: font.b },
  track: { height: 3, backgroundColor: colors.track },
  fill: { height: 3 },
}));
