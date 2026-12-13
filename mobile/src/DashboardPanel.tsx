// Phone live-dashboard tab. Joiner view: KPIs, filter bars, the array, hours.
// Host byte counts stay off this screen; the storage line is the rounded free-space field.
import { Pressable, StyleSheet, Text, View } from "react-native";
import { dashboardState, type DashboardRole, type DashboardView, type TelemetryPayload } from "./dashboardModel";
import { colors, font } from "./theme";

const FILTER_COLOR: Record<string, string> = {
  L: "#DCE6F0", R: "#FF7A7A", G: "#7FD88F", B: "#7FA8FF", Ha: "#E0566A", OIII: "#62D6BE", OSC: "#644DC4",
  SII: "#C9B6FF", "UV/IR-cut": "#9DB8FF", "L-eXtreme": "#F7A8C8", Other: "#7F93A7",
};

export function LiveTabs({ tab, onChange }: { tab: "dashboard" | "frames" | "timeline"; onChange: (tab: "dashboard" | "frames" | "timeline") => void }) {
  const items = [
    ["dashboard", "Dashboard"],
    ["frames", "Frames"],
    ["timeline", "Timeline"],
  ] as const;
  return (
    <View style={styles.tabs} testID="live-tabs">
      {items.map(([id, label]) => (
        <Pressable key={id} testID={`live-tab-${id}`} accessibilityRole="tab" accessibilityState={{ selected: tab === id }} onPress={() => onChange(id)} style={[styles.tab, tab === id && styles.tabOn]}>
          <Text style={[styles.tabText, tab === id && styles.tabTextOn]}>{label}</Text>
        </Pressable>
      ))}
    </View>
  );
}

export function DashboardPanel({ payload, role, viewerId }: { payload: TelemetryPayload | null; role: DashboardRole; viewerId?: string | null }) {
  const view = dashboardState(payload, role);
  const mine = view.rigs.find((row) => viewerId && row.id === String(viewerId)) || view.rigs.find((row) => !row.host) || view.rigs[0];
  return (
    <View testID="live-dashboard-panel" style={{ gap: 12 }}>
      <View style={styles.kpis}>
        <Kpi testID="kpi-array" k="Array online" v={view.onlineLabel} s={view.countsLabel} />
        <Kpi testID="kpi-integration" k="Integration" v={view.integration} s="accepted exposure" />
        <Kpi testID="kpi-accept" k="Accept rate" v={view.accept} s={`${view.accepted} in · ${view.rejected} rejected`} />
        <Kpi testID="kpi-my-hours" k="My hours" v={mine ? `${mine.hoursAcc} h` : "—"} s={mine ? `${mine.accepted} in · ${mine.rejected} rejected` : "accepted"} />
      </View>
      {view.storage.line ? <Text testID="joiner-storage" style={styles.storage}>{view.storage.line}</Text> : null}
      <Text style={styles.label}>Integration by filter</Text>
      <View style={styles.card}>
        {view.filters.length ? view.filters.map((row) => (
          <View key={row.name} style={styles.filterRow}>
            <View style={[styles.dot, { backgroundColor: FILTER_COLOR[row.name] || colors.ink3 }]} />
            <Text style={styles.filterName}>{row.name}</Text>
            <View style={styles.track}><View style={[styles.fill, { width: `${Math.max(4, row.share * 100)}%`, backgroundColor: FILTER_COLOR[row.name] || colors.ink3 }]} /></View>
            <Text style={styles.filterHours}>{row.hours}</Text>
          </View>
        )) : <Text style={styles.muted}>No accepted frames yet.</Text>}
      </View>
      <Text style={styles.label}>Live array</Text>
      <View style={styles.card}>
        {view.empty ? <Text testID="dashboard-empty" style={styles.muted}>Waiting for the first sub.</Text> : view.rigs.map((rig) => <RigRow key={rig.id || rig.name} rig={rig} />)}
      </View>
    </View>
  );
}

function Kpi({ k, v, s, testID }: { k: string; v: string; s: string; testID: string }) {
  return (
    <View style={styles.kpi} testID={testID}>
      <Text style={styles.k}>{k}</Text>
      <Text style={styles.v}>{v}</Text>
      <Text style={styles.s} numberOfLines={2}>{s}</Text>
    </View>
  );
}

function RigRow({ rig }: { rig: DashboardView["rigs"][number] }) {
  return (
    <View testID={`rig-${rig.name}`} accessibilityLabel={`${rig.name} ${rig.status}`} style={[styles.rig, { opacity: rig.opacity }]}>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={styles.rigName}>{rig.name}{rig.host ? "  HOST" : ""}</Text>
        <Text style={styles.muted}>{rig.filter} · {rig.exposure} · {rig.target}</Text>
        <Text style={styles.muted}>{rig.accepted} in · {rig.rejected} rejected · {rig.age}</Text>
      </View>
      <View style={{ alignItems: "flex-end", gap: 4 }}>
        <Text style={styles.status}>{rig.status}</Text>
        <Text style={styles.muted}>{rig.upload}</Text>
        {rig.progress != null ? <View style={styles.track}><View style={[styles.fill, { width: `${rig.progress}%`, backgroundColor: colors.pri }]} /></View> : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  tabs: { flexDirection: "row", gap: 4, padding: 4, borderRadius: 16, backgroundColor: colors.glass, borderWidth: 1, borderColor: colors.hair },
  tab: { flex: 1, height: 40, borderRadius: 12, alignItems: "center", justifyContent: "center" },
  tabOn: { backgroundColor: colors.pri + "29", borderWidth: 1, borderColor: colors.pri + "59" }, // 16% / 35% of the primary (cyan on the desktop shell, violet on iPhone)
  tabText: { color: colors.ink2, fontFamily: font.sb, fontSize: 14 },
  tabTextOn: { color: colors.pri },
  kpis: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  kpi: { width: "48%", flexGrow: 1, backgroundColor: colors.glass, borderRadius: 14, borderWidth: 1, borderColor: colors.hair, padding: 10 },
  k: { color: colors.ink3, fontFamily: font.b, fontSize: 11, letterSpacing: 0.6, textTransform: "uppercase" },
  v: { color: colors.ink, fontFamily: font.b, fontSize: 22, marginTop: 2 },
  s: { color: colors.ink3, fontFamily: font.m, fontSize: 12, marginTop: 4 },
  storage: { color: colors.ink3, fontFamily: font.m, fontSize: 12.5 },
  label: { color: colors.ink3, fontFamily: font.b, fontSize: 11.5, letterSpacing: 1.1, textTransform: "uppercase" },
  card: { backgroundColor: colors.glass, borderRadius: 18, borderWidth: 1, borderColor: colors.hair, paddingHorizontal: 14, paddingVertical: 8 },
  filterRow: { flexDirection: "row", alignItems: "center", gap: 8, height: 30 },
  filterName: { color: colors.ink, fontFamily: font.b, fontSize: 13.5, width: 72 },
  filterHours: { color: colors.ink, fontFamily: font.b, fontSize: 13, width: 64, textAlign: "right" },
  dot: { width: 9, height: 9, borderRadius: 5 },
  track: { flex: 1, height: 8, borderRadius: 4, backgroundColor: colors.track, overflow: "hidden" },
  fill: { height: 8, borderRadius: 4 },
  muted: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5 },
  rig: { flexDirection: "row", gap: 10, paddingVertical: 10, borderTopWidth: 1, borderTopColor: colors.line },
  rigName: { color: colors.ink, fontFamily: font.b, fontSize: 15 },
  status: { color: colors.acc, fontFamily: font.b, fontSize: 12, textTransform: "capitalize" },
});
