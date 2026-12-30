// My Equipment for iPhone: visual optical train, calibration row, Test Connection, Save Rig.
import { useRouter } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { Modal, Pressable, ScrollView, Text, View } from "react-native";
import { api } from "./api";
import { useEcosystemLabels } from "./useEcosystem";
import { asiair, useAsiair } from "./asiair/rn/controller";
import { CalibrationPicker } from "./CalibrationPicker";
import { calibrationEndpoint, type Selection } from "./calibrationSelection";
import { font } from "./theme";
import { phone } from "./phoneTokens";
import { themedSheet } from "./themedStyles";
import { AppearanceToggle } from "./Appearance";
import { OpticalTrain, type TrainSlot } from "./OpticalTrain";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

type Rig = {
  id: number;
  name?: string;
  is_default?: boolean;
  camera?: { model?: string; color?: string; pixel_um?: number };
  telescope?: { model?: string; aperture_mm?: number; focal_mm?: number };
  mount?: { model?: string };
  filter?: { model?: string } | null;
};

type Saved = Selection & { metadata?: Array<Record<string, unknown>> };

const CAL_CARDS = [
  { key: "light", title: "Lights", kind: "light" as const },
  { key: "dark", title: "Darks", kind: "dark" as const },
  { key: "flat", title: "Flats", kind: "flat" as const },
  { key: "bias", title: "Bias / Dark Flats", kind: "bias" as const },
];

function framesOf(rows: Saved[], kind: string, lights: number): { count: string; ready: boolean; status: string } {
  if (kind === "light") return { count: String(lights), ready: lights > 0, status: lights > 0 ? "Compatible" : "None yet" };
  const saved = rows.filter((row) => row.kind === kind || (kind === "bias" && row.kind === "darkflat"));
  const frames = saved.reduce((sum, row) => sum + (row.files?.length || 0), 0);
  const ready = saved.length > 0;
  return { count: ready ? String(frames || saved.length) : "0", ready, status: ready ? "Compatible" : "Not set" };
}

export function PhoneEquipment() {
  const router = useRouter();
  const asiairState = useAsiair();
  const gear = useEcosystemLabels();
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [rigId, setRigId] = useState<number | undefined>();
  const [rows, setRows] = useState<Saved[]>([]);
  const [lights, setLights] = useState(0);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [calKind, setCalKind] = useState<string | null>(null);
  const online = asiairState.phase === "connected";
  const discovering = asiairState.phase === "discovering";
  const pill = online ? "Connected" : discovering ? "Searching…" : "Disconnected";

  function reloadRigs(alive: () => boolean = () => true) {
    api("/api/me/rigs").then((body) => {
      if (!alive()) return;
      const list = (body?.rigs || []) as Rig[];
      setRigs(list);
      const current = list.find((row) => row.id === rigId) || list.find((row) => row.is_default) || list[0];
      if (current?.id) setRigId(current.id);
    }).catch(() => {});
    api("/api/me").then((body) => { if (alive()) setLights(Number(body?.stats?.sub_count || 0)); }).catch(() => {});
  }

  useEffect(() => {
    let live = true;
    reloadRigs(() => live);
    return () => { live = false; };
  }, []);

  useEffect(() => {
    if (!rigId) return;
    let live = true;
    api(calibrationEndpoint(rigId)).then((body) => { if (live) setRows(body.selections || []); }).catch(() => { if (live) setRows([]); });
    return () => { live = false; };
  }, [rigId]);

  const rig = rigs.find((row) => row.id === rigId);
  const filterModel = rig?.filter?.model?.trim() || "";
  const slots: TrainSlot[] = useMemo(() => {
    const scope = rig?.telescope?.model?.trim();
    const camera = rig?.camera?.model?.trim();
    const mount = rig?.mount?.model?.trim();
    return [
      {
        key: "telescope",
        title: "Telescope",
        line: scope || "No telescope",
        spec: scope && rig?.telescope?.focal_mm ? `${rig.telescope.focal_mm} mm · ${rig.telescope.aperture_mm || "—"} mm` : "Not set",
      },
      {
        key: "camera",
        title: "Camera",
        line: camera || "Not set",
        spec: camera ? `${(rig?.camera?.color || "osc").toUpperCase()}${rig?.camera?.pixel_um ? ` · ${rig.camera.pixel_um} µm` : ""}` : "Not set",
      },
      {
        key: "filter",
        title: "Filter Wheel",
        line: filterModel || "Not set",
        spec: filterModel ? "Configured" : "Not configured",
        dim: !filterModel,
      },
      {
        key: "mount",
        title: "Mount",
        line: mount || "Not set",
        spec: mount ? "Ready" : "Not set",
      },
      {
        key: "controller",
        title: gear.short,
        line: gear.short,
        spec: online ? "Connected" : "Disconnected",
      },
    ];
  }, [rig, filterModel, gear.short, online]);

  return (
    <View style={styles.screen} testID="phone-equipment">
      <View style={styles.header}>
        <Text style={styles.heading} accessibilityRole="header">My Equipment</Text>
        <View style={styles.headerRight}>
          <View style={styles.status} testID="equipment-status">
            <View style={[styles.dot, { backgroundColor: online ? "#22C55E" : "#8EA0B5" }]} />
            <Text style={styles.support}>{pill}</Text>
          </View>
          <Pressable
            style={styles.refresh}
            onPress={() => { reloadRigs(); void asiair.discover(); }}
            accessibilityRole="button"
            accessibilityLabel="Refresh equipment"
            testID="equipment-refresh"
          >
            <Text style={styles.refreshText}>↻</Text>
          </Pressable>
          <AppearanceToggle compact />
        </View>
      </View>

      <Pressable style={styles.picker} onPress={() => setPickerOpen(true)} testID="rig-picker" accessibilityRole="button">
        <Text style={styles.pickerText} numberOfLines={1}>{rig?.name || "No imaging rig saved"} ⌄</Text>
      </Pressable>

      <OpticalTrain slots={slots} onPress={() => router.push((rigId ? `/profile/rig?id=${rigId}` : "/profile/rig") as never)} />

      <View style={styles.calRow} accessibilityLabel="Calibration cards">
        {CAL_CARDS.map((item) => {
          const meta = framesOf(rows, item.kind, lights);
          return (
            <Pressable
              key={item.key}
              style={styles.calCard}
              onPress={() => setCalKind(item.key)}
              testID={`calibration-card-${item.kind}`}
              accessibilityRole="button"
            >
              <View style={styles.calHead}>
                <View style={[styles.check, { backgroundColor: meta.ready ? "#22C55E" : phone.selected }]}>
                  <Text style={styles.checkText}>{meta.ready ? "✓" : "·"}</Text>
                </View>
                <Text style={styles.calTitle} numberOfLines={1}>{item.title}</Text>
              </View>
              <Text style={styles.calCount} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.75}>{meta.count}</Text>
              <Text style={styles.calStatus} numberOfLines={1}>{meta.status}</Text>
              <View style={styles.track}><View style={[styles.fill, { width: meta.ready ? "100%" : "8%" }]} /></View>
            </Pressable>
          );
        })}
      </View>

      <View style={styles.actions}>
        <Pressable
          style={styles.outline}
          onPress={() => { void asiair.discover(); }}
          disabled={discovering}
          accessibilityRole="button"
          accessibilityLabel={gear.find}
          testID="equipment-find"
        >
          <Text style={styles.outlineText}>{discovering ? "Searching…" : "Test Connection"}</Text>
          {/* default Find ASIAIR */}
        </Pressable>
        <Pressable
          style={styles.save}
          onPress={() => router.push((rigId ? `/profile/rig?id=${rigId}` : "/profile/rig") as never)}
          accessibilityRole="button"
          testID="save-rig"
        >
          <Text style={styles.saveText}>Save Rig</Text>
        </Pressable>
      </View>
      {asiairState.error ? <Text style={styles.error}>{asiairState.error}</Text> : null}
      {gear.setup_prompt ? <Text style={styles.hint} testID="equipment-setup-prompt" numberOfLines={1}>{gear.setup_prompt}</Text> : null}

      <Modal visible={pickerOpen} transparent animationType="fade" onRequestClose={() => setPickerOpen(false)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <Pressable style={styles.scrim} onPress={() => setPickerOpen(false)}>
          <View style={styles.sheet}>
            {rigs.map((row) => (
              <Pressable key={row.id} style={styles.sheetRow} onPress={() => { setRigId(row.id); setPickerOpen(false); }}>
                <Text style={styles.sheetText}>{row.name || `Rig ${row.id}`}</Text>
              </Pressable>
            ))}
            <Pressable style={styles.sheetRow} onPress={() => { setPickerOpen(false); router.push("/profile/rig"); }}>
              <Text style={styles.sheetText}>Add or edit rig</Text>
            </Pressable>
          </View>
        </Pressable>
      </Modal>

      <Modal visible={!!calKind} transparent animationType="fade" onRequestClose={() => setCalKind(null)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <View style={styles.scrim}>
          <View style={styles.calSheet}>
            <Text style={styles.heading}>{CAL_CARDS.find((item) => item.key === calKind)?.title || "Calibration"}</Text>
            {rigId ? <CalibrationPicker rigId={rigId} onChange={setRows} /> : <Text style={styles.hint}>Save an imaging rig to set calibration sources.</Text>}
            <Pressable onPress={() => setCalKind(null)} style={styles.save}><Text style={styles.saveText}>Done</Text></Pressable>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = themedSheet(() => ({
  screen: { flex: 1, height: "100%", minHeight: 0, backgroundColor: phone.canvas, paddingHorizontal: 4, paddingTop: 4, paddingBottom: 6, gap: 8 },
  header: { height: 32, flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  heading: { color: phone.ink, fontFamily: font.b, fontSize: 20, fontWeight: "700" },
  headerRight: { flexDirection: "row", alignItems: "center", gap: 6 },
  status: { flexDirection: "row", alignItems: "center", gap: 6, backgroundColor: phone.selected, borderRadius: 13, paddingHorizontal: 8, height: 26 },
  support: { color: phone.body, fontFamily: font.m, fontSize: 11 },
  refresh: { width: 28, height: 28, borderRadius: 14, borderWidth: 1, borderColor: phone.line, alignItems: "center", justifyContent: "center" },
  refreshText: { color: phone.ink, fontSize: 14 },
  picker: { alignSelf: "flex-start", height: 28, paddingHorizontal: 10, borderRadius: 14, backgroundColor: phone.surface, borderWidth: 1, borderColor: phone.line, justifyContent: "center" },
  pickerText: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
  calRow: { flexDirection: "row", gap: 8 },
  calCard: { flex: 1, minWidth: 0, backgroundColor: phone.surface, borderRadius: 12, padding: 8, borderWidth: 1, borderColor: phone.line, gap: 4 },
  calHead: { flexDirection: "row", alignItems: "center", gap: 6 },
  check: { width: 16, height: 16, borderRadius: 8, alignItems: "center", justifyContent: "center" },
  checkText: { color: "#FFFFFF", fontSize: 10, fontFamily: font.b },
  calTitle: { color: phone.ink, fontFamily: font.b, fontSize: 11, flex: 1 },
  calCount: { color: phone.ink, fontFamily: font.b, fontSize: 16, fontVariant: ["tabular-nums"] },
  calStatus: { color: phone.teal, fontFamily: font.m, fontSize: 11 },
  track: { height: 4, borderRadius: 2, backgroundColor: phone.selected, overflow: "hidden", marginTop: 4 },
  fill: { height: 4, backgroundColor: phone.teal },
  actions: { flexDirection: "row", alignItems: "center", gap: 8, marginTop: "auto" },
  outline: { height: 32, paddingHorizontal: 14, borderRadius: 16, borderWidth: 1, borderColor: phone.line, justifyContent: "center" },
  outlineText: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
  save: { height: 32, paddingHorizontal: 14, borderRadius: 16, backgroundColor: "#f5b841", justifyContent: "center" },
  saveText: { color: "#1a1208", fontFamily: font.b, fontSize: 12 },
  error: { color: phone.live, fontFamily: font.r, fontSize: 11 },
  hint: { color: phone.muted, fontFamily: font.r, fontSize: 10 },
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", padding: 24 },
  sheet: { backgroundColor: phone.surface, borderRadius: 12, padding: 8 },
  sheetRow: { minHeight: 36, justifyContent: "center", paddingHorizontal: 10 },
  sheetText: { color: phone.ink, fontFamily: font.sb, fontSize: 13 },
  calSheet: { backgroundColor: phone.surface, borderRadius: 12, padding: 12, maxHeight: "90%", gap: 8 },
  dot: { width: 8, height: 8, borderRadius: 4 },
}));
