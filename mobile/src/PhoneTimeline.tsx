// iPhone contributor timeline. Same payload as Windows 1.0.3.4 ContributorTimeline.
import { ScrollView, Text, View } from "react-native";
import type { TimelinePayload } from "./starboard/ContributorTimeline";
import { font } from "./theme";
import { phone, phoneType } from "./phoneTokens";
import { themedSheet } from "./themedStyles";

const TONE: Record<string, string> = {
  L: "#F2F6FC",
  R: "#FF7A7A",
  G: "#7FD88F",
  B: "#7FA8FF",
  Ha: "#F7A8C8",
  HA: "#F7A8C8",
  OIII: "#22D3D8",
  SII: "#FFB66E",
  OSC: "#C9B6FF",
};

function tone(filter: string) {
  return TONE[filter] || TONE[filter.toUpperCase()] || phone.muted;
}

function ms(value?: string | null) {
  const stamp = value ? Date.parse(value) : Number.NaN;
  return Number.isFinite(stamp) ? stamp : null;
}

function clock(value: number) {
  return new Date(value).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function labelFor(status?: string) {
  if (status === "imaging") return "Imaging";
  if (status === "uploading") return "Uploading";
  if (status === "clouds") return "Clouds";
  if (status === "offline") return "Disconnected";
  return "Idle";
}

function statusTone(status?: string) {
  if (status === "imaging") return phone.ready;
  if (status === "uploading") return phone.teal;
  if (status === "clouds") return phone.amber;
  return "#8EA0B5";
}

export function PhoneTimeline({ data, loading }: { data: TimelinePayload | null; loading?: boolean }) {
  if (loading && !data) {
    return (
      <View style={styles.card} testID="contributor-timeline">
        <Text style={styles.body}>Loading the contributor timeline…</Text>
      </View>
    );
  }
  if (!data || data.empty || !(data.rigs || []).length) {
    return (
      <View style={styles.card} testID="contributor-timeline">
        <Text style={styles.section}>Contributor timeline</Text>
        <Text style={styles.body}>No frames yet. Exposure bars appear here as each rig sends lights.</Text>
      </View>
    );
  }

  const start = ms(data.started_at) ?? Math.min(...(data.rigs || []).flatMap((rig) => rig.frames.map((frame) => ms(frame.started_at) || Date.now())));
  const end = Math.max(ms(data.ended_at) ?? start, start + 60_000);
  const span = Math.max(end - start, 60_000);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((share) => start + span * share);
  const filters = data.filters?.length ? data.filters : [...new Set((data.rigs || []).flatMap((rig) => rig.frames.map((frame) => frame.filter)))];
  const trackWidth = "100%" as const;

  return (
    <View style={styles.card} testID="contributor-timeline">
      <View style={styles.head}>
        <Text style={styles.section}>Contributor timeline</Text>
        <Text style={styles.support}>{data.frame_count || 0} frames · {(data.rigs?.length || 0) === 1 ? "1 rig" : `${data.rigs?.length || 0} rigs`}</Text>
      </View>
      <View style={styles.legend} accessibilityLabel="Filter legend">
        {filters.map((filter) => (
          <View key={filter} style={styles.legendItem}>
            <View style={[styles.swatch, { backgroundColor: tone(filter) }]} />
            <Text style={styles.support}>{filter}</Text>
          </View>
        ))}
        <View style={styles.legendItem}>
          <View style={styles.gapKey} />
          <Text style={styles.support}>Gap</Text>
        </View>
        <View style={styles.legendItem}>
          <View style={styles.pauseKey} />
          <Text style={styles.support}>Clouds / interruption</Text>
        </View>
      </View>
      {(data.rigs || []).map((rig) => (
        <View key={rig.id} style={styles.row} testID={`timeline-rig-${rig.name}`}>
          <View style={styles.rowHead}>
            <Text style={styles.rigName}>{rig.name}</Text>
            <View style={styles.status}>
              <View style={[styles.dot, { backgroundColor: statusTone(rig.status) }]} />
              <Text style={styles.support}>{labelFor(rig.status)}</Text>
            </View>
          </View>
          <ScrollView horizontal showsHorizontalScrollIndicator nestedScrollEnabled style={styles.trackScroll} contentContainerStyle={{ minWidth: "100%" }}>
            <View style={{ width: "100%", minWidth: 320 }}>
              <View style={styles.axis}>
                {ticks.map((tick) => <Text key={tick} style={styles.tick}>{clock(tick)}</Text>)}
              </View>
              <View style={styles.track}>
                {(rig.gaps || []).map((gap, index) => {
                  const a = ms(gap.started_at);
                  const b = ms(gap.ended_at);
                  if (a == null || b == null) return null;
                  return <View key={`gap-${index}`} style={[styles.gap, { left: `${((a - start) / span) * 100}%`, width: `${Math.max(((b - a) / span) * 100, 0.6)}%` }]} />;
                })}
                {(rig.pauses || []).map((pause, index) => {
                  const a = ms(pause.started_at);
                  if (a == null) return null;
                  return <View key={`pause-${index}`} style={[styles.pause, { left: `${((a - start) / span) * 100}%` }]} />;
                })}
                {rig.frames.map((frame) => {
                  const a = ms(frame.started_at);
                  if (a == null) return null;
                  const width = Math.max(((Math.max(frame.exposure_s, 30) * 1000) / span) * 100, 1.2);
                  return (
                    <View
                      key={frame.id}
                      style={[
                        styles.bar,
                        { left: `${((a - start) / span) * 100}%`, width: `${width}%`, backgroundColor: tone(frame.filter) },
                        frame.rejected ? styles.rejected : null,
                      ]}
                    />
                  );
                })}
              </View>
            </View>
          </ScrollView>
        </View>
      ))}
    </View>
  );
}

const styles = themedSheet(() => ({
  card: {
    backgroundColor: phone.surface,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: phone.line,
    padding: 16,
    gap: 12,
  },
  head: { flexDirection: "row", justifyContent: "space-between", alignItems: "baseline", gap: 8, flexWrap: "wrap" },
  section: { color: phone.ink, fontFamily: font.b, ...phoneType.section },
  body: { color: phone.body, fontFamily: font.r, ...phoneType.body },
  support: { color: phone.body, fontFamily: font.m, ...phoneType.support },
  legend: { flexDirection: "row", flexWrap: "wrap", gap: 10 },
  legendItem: { flexDirection: "row", alignItems: "center", gap: 6, minHeight: 24 },
  swatch: { width: 12, height: 12, borderRadius: 3 },
  gapKey: { width: 12, height: 12, borderRadius: 3, borderWidth: 1, borderStyle: "dashed", borderColor: "#8EA0B5" },
  pauseKey: { width: 12, height: 12, borderRadius: 3, backgroundColor: phone.amber },
  row: { gap: 8, paddingTop: 4 },
  rowHead: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", gap: 8 },
  rigName: { color: phone.ink, fontFamily: font.b, fontSize: 16, flex: 1 },
  status: { flexDirection: "row", alignItems: "center", gap: 6, backgroundColor: phone.canvas, borderRadius: 999, paddingHorizontal: 10, minHeight: 28 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  trackScroll: { width: "100%" },
  axis: { flexDirection: "row", justifyContent: "space-between", marginBottom: 6 },
  tick: { color: phone.muted, fontFamily: font.m, fontSize: 13, flexShrink: 0 },
  track: { position: "relative", height: 28, borderRadius: 8, backgroundColor: phone.raised, overflow: "hidden" },
  bar: { position: "absolute", top: 6, height: 16, borderRadius: 4, minWidth: 6 },
  rejected: { opacity: 0.45, borderWidth: 1, borderColor: phone.live },
  gap: { position: "absolute", top: 0, bottom: 0, backgroundColor: "rgba(142,160,181,0.22)" },
  pause: { position: "absolute", top: 0, width: 3, height: "100%", backgroundColor: phone.amber },
}));
