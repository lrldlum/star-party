// Full mobile Calibration tab: manage and upload Darks, Flats, Bias, and Dark Flats per rig.
import { useEffect, useState } from "react";
import { Modal, Pressable, ScrollView, Text, View, useWindowDimensions } from "react-native";
import { api } from "./api";
import { CalibrationPicker } from "./CalibrationPicker";
import { calibrationEndpoint, type Selection } from "./calibrationSelection";
import type { CalibrationKind } from "./asiair/names";
import { AppearanceToggle } from "./Appearance";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";

type Rig = { id: number; name?: string; is_default?: boolean };
type Saved = Selection & { metadata?: Array<Record<string, unknown>> };

const KINDS: Array<{ kind: CalibrationKind; title: string }> = [
  { kind: "dark", title: "Master Dark" },
  { kind: "flat", title: "Master Flat" },
  { kind: "bias", title: "Master Bias" },
  { kind: "darkflat", title: "Dark Flats" },
];

function framesOf(rows: Saved[], kind: CalibrationKind): { count: string; ready: boolean } {
  const saved = rows.filter((row) => row.kind === kind);
  const frames = saved.reduce((sum, row) => sum + (row.files?.length || 0), 0);
  return { count: saved.length ? String(frames || saved.length) : "0", ready: saved.length > 0 };
}

export function PhoneCalibration() {
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [rigId, setRigId] = useState<number | undefined>();
  const [rows, setRows] = useState<Saved[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [calKind, setCalKind] = useState<CalibrationKind | null>(null);

  useEffect(() => {
    let live = true;
    api("/api/me/rigs").then((body) => {
      if (!live) return;
      const list = (body?.rigs || []) as Rig[];
      setRigs(list);
      const current = list.find((row) => row.is_default) || list[0];
      if (current?.id) setRigId(current.id);
    }).catch(() => {});
    return () => { live = false; };
  }, []);

  useEffect(() => {
    if (!rigId) return;
    let live = true;
    api(calibrationEndpoint(rigId)).then((body) => { if (live) setRows(body.selections || []); }).catch(() => { if (live) setRows([]); });
    return () => { live = false; };
  }, [rigId]);

  const rig = rigs.find((row) => row.id === rigId);
  const { height } = useWindowDimensions();
  const sheetH = Math.max(220, height - 16);

  return (
    <View style={st.screen} testID="phone-calibration">
      <View style={st.header}>
        <Text style={st.heading} accessibilityRole="header">Calibration</Text>
        <AppearanceToggle compact />
      </View>
      <Pressable style={st.picker} onPress={() => setPickerOpen(true)} testID="calibration-rig-picker" accessibilityRole="button">
        <Text style={st.pickerText} numberOfLines={1}>{rig?.name || "No imaging rig saved"} ⌄</Text>
      </Pressable>
      <ScrollView style={{ flex: 1, minHeight: 0 }} contentContainerStyle={st.grid}>
        {KINDS.map((item) => {
          const meta = framesOf(rows, item.kind);
          return (
            <View key={item.kind} style={st.card} testID={`cal-tab-${item.kind}`}>
              <Text style={st.cardTitle}>{item.title}</Text>
              <Text style={st.cardCount}>{meta.count}</Text>
              <Text style={[st.cardStatus, { color: meta.ready ? "#16A34A" : phone.live }]}>{meta.ready ? "Ready" : "Missing"}</Text>
              <Pressable
                style={st.select}
                onPress={() => setCalKind(item.kind)}
                accessibilityRole="button"
                accessibilityLabel={`Select ${item.title}`}
                testID={`cal-tab-select-${item.kind}`}
              >
                <Text style={st.selectText}>Select</Text>
              </Pressable>
            </View>
          );
        })}
      </ScrollView>

      <Modal visible={pickerOpen} transparent animationType="fade" onRequestClose={() => setPickerOpen(false)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <Pressable style={st.scrim} onPress={() => setPickerOpen(false)}>
          <View style={st.sheet}>
            {rigs.map((row) => (
              <Pressable key={row.id} style={st.sheetRow} onPress={() => { setRigId(row.id); setPickerOpen(false); }}>
                <Text style={st.sheetText}>{row.name || `Rig ${row.id}`}</Text>
              </Pressable>
            ))}
          </View>
        </Pressable>
      </Modal>

      <Modal visible={!!calKind} transparent animationType="fade" onRequestClose={() => setCalKind(null)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <View style={st.scrim}>
          <View style={[st.calSheet, { height: sheetH, maxHeight: sheetH }]}>
            <Text style={st.heading}>{KINDS.find((item) => item.kind === calKind)?.title || "Calibration"}</Text>
            <ScrollView style={{ flex: 1, minHeight: 0 }} keyboardShouldPersistTaps="handled">
              {rigId && calKind ? <CalibrationPicker rigId={rigId} kinds={[calKind]} onChange={setRows} /> : <Text style={st.hint}>Save an imaging rig to set calibration sources.</Text>}
            </ScrollView>
            <Pressable onPress={() => setCalKind(null)} style={st.done}><Text style={st.doneText}>Done</Text></Pressable>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const st = themedSheet(() => ({
  screen: { flex: 1, height: "100%", minHeight: 0, backgroundColor: phone.canvas, paddingHorizontal: 12, paddingTop: 8, paddingBottom: 8, gap: 8 },
  header: { height: 32, flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  heading: { color: phone.ink, fontFamily: font.b, fontSize: 20, fontWeight: "700" },
  picker: { alignSelf: "flex-start", height: 28, paddingHorizontal: 10, borderRadius: 14, backgroundColor: phone.surface, borderWidth: 1, borderColor: phone.line, justifyContent: "center" },
  pickerText: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: 8, paddingBottom: 8 },
  card: { width: "48%", minWidth: 140, flexGrow: 1, backgroundColor: phone.surface, borderRadius: 12, padding: 10, borderWidth: 1, borderColor: phone.line, gap: 4 },
  cardTitle: { color: phone.ink, fontFamily: font.b, fontSize: 13 },
  cardCount: { color: phone.ink, fontFamily: font.b, fontSize: 18, fontVariant: ["tabular-nums"] },
  cardStatus: { fontFamily: font.m, fontSize: 12 },
  select: { alignSelf: "flex-start", height: 26, paddingHorizontal: 10, borderRadius: 13, backgroundColor: phone.selected, justifyContent: "center", marginTop: 4 },
  selectText: { color: phone.ink, fontFamily: font.b, fontSize: 12 },
  hint: { color: phone.muted, fontFamily: font.r, fontSize: 12 },
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", padding: 8 },
  sheet: { backgroundColor: phone.surface, borderRadius: 12, padding: 8 },
  sheetRow: { minHeight: 36, justifyContent: "center", paddingHorizontal: 10 },
  sheetText: { color: phone.ink, fontFamily: font.sb, fontSize: 13 },
  calSheet: { backgroundColor: phone.surface, borderRadius: 12, padding: 12, gap: 8, overflow: "hidden" },
  done: { alignSelf: "flex-end", height: 32, paddingHorizontal: 14, borderRadius: 16, backgroundColor: phone.amber, justifyContent: "center" },
  doneText: { color: phone.amberInk, fontFamily: font.b, fontSize: 12 },
}));
