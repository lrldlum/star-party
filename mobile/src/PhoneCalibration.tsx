// Full mobile Calibration tab: manage and upload Darks, Flats, Bias, and Dark Flats per rig.
import { useLocalSearchParams } from "expo-router";
import { useEffect, useState } from "react";
import { Modal, Pressable, ScrollView, Text, View } from "react-native";
import { api } from "./api";
import { calibrationEndpoint } from "./calibrationSelection";
import type { CalibrationKind } from "./asiair/names";
import { AppearanceToggle } from "./Appearance";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";
import { CalibrationDetailSheet } from "./CalibrationDetailSheet";
import { RIG_CALIBRATION_KINDS, rigCalibrationStatus, type SavedCalibration } from "./rigCalibrationStatus";

type Rig = { id: number; name?: string; is_default?: boolean };

export function PhoneCalibration() {
  const params = useLocalSearchParams<{ kind?: string }>();
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [rigId, setRigId] = useState<number | undefined>();
  const [rows, setRows] = useState<SavedCalibration[]>([]);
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

  useEffect(() => {
    const kind = params.kind;
    if (kind === "dark" || kind === "flat" || kind === "bias" || kind === "darkflat") setCalKind(kind);
  }, [params.kind]);

  const rig = rigs.find((row) => row.id === rigId);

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
        {RIG_CALIBRATION_KINDS.map((item) => {
          const meta = rigCalibrationStatus(rows, item.kind, item.title);
          return (
            <View key={item.kind} style={st.card} testID={`cal-tab-${item.kind}`}>
              <Text style={st.cardTitle}>{item.title}</Text>
              <Text style={st.cardCount}>{meta.frames}</Text>
              <Text style={[st.cardStatus, { color: meta.ready ? phone.ready : phone.live }]}>
                {meta.ready ? (meta.capturedLabel ? `Taken ${meta.capturedLabel}` : "Ready") : "Missing"}
              </Text>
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

      <CalibrationDetailSheet
        visible={!!calKind}
        kind={calKind}
        rigId={rigId}
        onClose={() => setCalKind(null)}
        onChange={setRows}
      />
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
  select: { alignSelf: "flex-start", minHeight: 44, paddingHorizontal: 10, borderRadius: 13, backgroundColor: phone.selected, justifyContent: "center", marginTop: 4 },
  selectText: { color: phone.ink, fontFamily: font.b, fontSize: 12 },
  hint: { color: phone.muted, fontFamily: font.r, fontSize: 12 },
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", padding: 8 },
  sheet: { backgroundColor: phone.surface, borderRadius: 12, padding: 8 },
  sheetRow: { minHeight: 36, justifyContent: "center", paddingHorizontal: 10 },
  sheetText: { color: phone.ink, fontFamily: font.sb, fontSize: 13 },
}));
