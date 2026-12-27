// My Equipment for iPhone: rig health, four calibration cards, source picker, Save Rig.
import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { api } from "./api";
import { useEcosystemLabels } from "./useEcosystem";
import { asiair, useAsiair } from "./asiair/rn/controller";
import { CalibrationPicker } from "./CalibrationPicker";
import { calibrationEndpoint, type Selection } from "./calibrationSelection";
import { font } from "./theme";
import { phone, phoneType } from "./phoneTokens";
import { themedSheet } from "./themedStyles";

type Rig = {
  id: number;
  name?: string;
  is_default?: boolean;
  camera?: { model?: string };
  telescope?: { model?: string };
  mount?: { model?: string };
};

type Saved = Selection & { metadata?: Array<Record<string, unknown>> };

const KINDS = [
  { kind: "flat" as const, title: "Flats", note: "Correct dust and vignetting on the lights." },
  { kind: "dark" as const, title: "Darks", note: "Match the light exposure, gain, and temperature." },
  { kind: "bias" as const, title: "Bias", note: "Zero-second bias frames. These are not dark flats." },
  { kind: "darkflat" as const, title: "Dark Flats", note: "Dark frames matched to the flat exposure. Distinct from bias." },
];

function summary(row: Saved | undefined) {
  const meta = (row?.metadata || [])[0] || {};
  return {
    source: row?.source === "asiair" ? "ASIAIR" : row?.source === "local" ? "Local files" : "Auto match",
    frames: row?.files?.length ?? 0,
    exposure: meta.exptime != null ? `${meta.exptime}s` : "—",
    gain: meta.gain != null ? String(meta.gain) : "—",
    temp: meta.temp != null ? `${meta.temp}°C` : "—",
    valid: row ? (row.warnings?.length ? "Check warnings" : "Saved") : "Not saved",
  };
}

export function PhoneEquipment() {
  const router = useRouter();
  const asiairState = useAsiair();
  const gear = useEcosystemLabels();
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [rigId, setRigId] = useState<number | undefined>();
  const [rows, setRows] = useState<Saved[]>([]);
  const online = asiairState.phase === "connected";
  const discovering = asiairState.phase === "discovering";
  const pill = online ? "Connected" : discovering ? "Searching…" : asiairState.phase === "error" ? "Disconnected" : "Disconnected";

  useEffect(() => {
    api("/api/me/rigs").then((body) => {
      const list = (body?.rigs || []) as Rig[];
      setRigs(list);
      const current = list.find((row) => row.is_default) || list[0];
      if (current?.id) setRigId(current.id);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (!rigId) return;
    api(calibrationEndpoint(rigId)).then((body) => setRows(body.selections || [])).catch(() => setRows([]));
  }, [rigId]);

  const rig = rigs.find((row) => row.id === rigId);
  const camera = rig?.camera?.model || "Camera not set";
  const scope = rig?.telescope?.model || "Telescope not set";
  const ready = [
    { ok: online, label: online ? gear.connected : gear.disconnected },
    { ok: !!rig, label: rig ? `Rig ${rig.name || "saved"}` : "No imaging rig saved" },
    { ok: rows.some((row) => row.kind === "flat"), label: rows.some((row) => row.kind === "flat") ? "Flats saved" : "Flats not saved" },
    { ok: rows.some((row) => row.kind === "darkflat" || row.kind === "bias" || row.kind === "dark"), label: "Dark, bias, or dark-flat set" },
  ];

  return (
    <View style={styles.screen} testID="phone-equipment">
      <ScrollView style={{ flex: 1, minHeight: 0 }} contentContainerStyle={styles.content} testID="phone-equipment-scroll">
        <View style={styles.head}>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={styles.heading} accessibilityRole="header">My Equipment</Text>
            <Text style={styles.body}>Connection, rig health, and the four calibration sets for this phone.</Text>
          </View>
          <View style={styles.status} testID="equipment-status">
            <View style={[styles.dot, { backgroundColor: online ? phone.ready : "#8EA0B5" }]} />
            <Text style={styles.support}>{pill}</Text>
          </View>
        </View>

        <View style={styles.split}>
        <View style={styles.col}>
        <View style={styles.card} testID="rig-health-card">
          <Text style={styles.section}>{rig?.name || "Imaging rig"}</Text>
          <Text style={styles.body}>{camera} · {scope}{rig?.mount?.model ? ` · ${rig.mount.model}` : ""}</Text>
          <Text style={styles.body}>{online ? `Camera reachable through the connected ${gear.short}.` : `${gear.connect_short} to read the camera and pull frames.`}</Text>
          {gear.setup_prompt ? <Text style={styles.body} testID="equipment-setup-prompt">{gear.setup_prompt}</Text> : null}
          <View style={styles.ready}>
            {ready.map((item) => (
              <View key={item.label} style={styles.readyRow}>
                <View style={[styles.dot, { backgroundColor: item.ok ? phone.ready : "#8EA0B5" }]} />
                <Text style={styles.body}>{item.label}</Text>
              </View>
            ))}
          </View>
          {!online ? (
            <Pressable
              style={styles.primary}
              onPress={() => { void asiair.discover(); }}
              disabled={discovering}
              accessibilityRole="button"
              testID="equipment-find"
            >
              <Text style={styles.primaryText}>{discovering ? "Searching…" : gear.find}</Text>
              {/* default Find ASIAIR */}
            </Pressable>
          ) : null}
          {asiairState.error ? <Text style={styles.body}>{asiairState.error}</Text> : null}
        </View>
        </View>
        <View style={styles.col}>
        <View style={styles.calGrid} accessibilityLabel="Calibration cards">
          {KINDS.map((item) => {
            const saved = rows.find((row) => row.kind === item.kind);
            const meta = summary(saved);
            return (
              <View key={item.kind} style={styles.calCard} testID={`calibration-card-${item.kind}`}>
                <Text style={styles.section}>{item.title}</Text>
                <Text style={styles.body}>{item.note}</Text>
                {([
                  ["Source", meta.source],
                  ["Frames", meta.frames || "—"],
                  ["Exposure", meta.exposure],
                  ["Gain", meta.gain],
                  ["Temperature", meta.temp],
                  ["Validity", meta.valid],
                ] as const).map(([label, value]) => (
                  <View key={label} style={styles.metaRow}>
                    <Text style={styles.metaLabel}>{label}</Text>
                    <Text style={styles.metaValue}>{String(value)}</Text>
                  </View>
                ))}
              </View>
            );
          })}
        </View>

        {rigId ? <CalibrationPicker rigId={rigId} onChange={setRows} /> : <Text style={styles.body}>Save an imaging rig to set calibration sources.</Text>}
        </View>
        </View>
      </ScrollView>
      <View style={styles.saveBar}>
        <Pressable
          style={[styles.primary, styles.savePill]}
          onPress={() => router.push((rigId ? `/profile/rig?id=${rigId}` : "/profile/rig") as never)}
          accessibilityRole="button"
          testID="save-rig"
        >
          <Text style={styles.primaryText}>Save Rig</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = themedSheet(() => ({
  screen: { flex: 1, height: "100%", minHeight: 0, backgroundColor: phone.canvas },
  content: { padding: 12, paddingBottom: 16, gap: 10, flexGrow: 1 },
  split: { flexDirection: "row", alignItems: "stretch", gap: 12, flex: 1 },
  col: { flex: 1, minWidth: 0, gap: 12 },
  head: { flexDirection: "row", alignItems: "flex-start", gap: 12 },
  heading: { color: phone.ink, fontFamily: font.b, fontSize: 28, lineHeight: 34, fontWeight: "700" },
  section: { color: phone.ink, fontFamily: font.b, ...phoneType.section },
  body: { color: phone.body, fontFamily: font.r, ...phoneType.body },
  support: { color: phone.body, fontFamily: font.m, ...phoneType.support },
  status: { flexDirection: "row", alignItems: "center", gap: 6, backgroundColor: phone.selected, borderRadius: 13, paddingHorizontal: 10, height: 26 },
  card: { backgroundColor: phone.surface, borderRadius: 12, padding: 16, gap: 8 },
  ready: { gap: 8, marginTop: 4 },
  readyRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  calGrid: { gap: 0, backgroundColor: phone.surface, borderRadius: 12, overflow: "hidden" },
  calCard: { padding: 16, gap: 6, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: phone.hair },
  metaRow: { flexDirection: "row", justifyContent: "space-between", gap: 12, minHeight: 24 },
  metaLabel: { color: phone.muted, fontFamily: font.m, fontSize: 14 },
  metaValue: { color: phone.ink, fontFamily: font.sb, fontSize: 15, fontVariant: ["tabular-nums"] },
  primary: {
    height: 32,
    borderRadius: 16,
    backgroundColor: phone.amber,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: 18,
    alignSelf: "flex-start",
  },
  savePill: {
    alignSelf: "flex-end",
  },
  primaryText: { color: phone.amberInk, fontFamily: font.b, fontSize: 14 },
  saveBar: {
    flexShrink: 0,
    paddingHorizontal: 16,
    paddingTop: 8,
    paddingBottom: 10,
    backgroundColor: phone.frost,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: phone.hair,
    alignItems: "flex-end",
  },
}));
