// Shared Calibration detail: about 420 pt wide, scrollable, notch-safe, Done top-right.
import { useEffect, useState } from "react";
import { Modal, Pressable, ScrollView, Text, View, useWindowDimensions } from "react-native";
import { CalibrationPicker } from "./CalibrationPicker";
import type { CalibrationKind } from "./asiair/names";
import { api } from "./api";
import { calibrationEndpoint, type Selection } from "./calibrationSelection";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";
import { usePhoneInsets } from "./PhoneTabBar";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";
import { RIG_CALIBRATION_KINDS, formatCaptureDate, rigCalibrationStatus, type SavedCalibration } from "./rigCalibrationStatus";

export function CalibrationDetailSheet({
  visible, kind, rigId, onClose, onChange,
}: {
  visible: boolean;
  kind: CalibrationKind | null;
  rigId?: number;
  onClose: () => void;
  onChange?: (rows: Selection[]) => void;
}) {
  const { width, height } = useWindowDimensions();
  const ins = usePhoneInsets();
  const [rows, setRows] = useState<SavedCalibration[]>([]);
  const [loaded, setLoaded] = useState(false);
  const title = RIG_CALIBRATION_KINDS.find((item) => item.kind === kind)?.title || "Calibration";
  const sheetW = Math.min(420, Math.max(280, width - Math.max(16, ins.left) - Math.max(16, ins.right)));
  const sheetH = Math.max(240, height - Math.max(12, ins.top) - Math.max(12, ins.bottom));
  const status = kind ? rigCalibrationStatus(rows, kind, title) : null;
  const saved = rows.find((row) => row.kind === kind);

  useEffect(() => {
    if (!visible || !rigId) return;
    let live = true;
    setLoaded(false);
    api(calibrationEndpoint(rigId)).then((body) => { if (live) { setRows(body.selections || []); setLoaded(true); } }).catch(() => { if (live) { setRows([]); setLoaded(true); } });
    return () => { live = false; };
  }, [visible, rigId]);

  return (
    <Modal visible={visible && !!kind} transparent animationType="fade" onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
      <View style={[st.scrim, { paddingTop: Math.max(10, ins.top), paddingBottom: Math.max(10, ins.bottom), paddingLeft: Math.max(10, ins.left), paddingRight: Math.max(10, ins.right) }]}>
        <View style={[st.sheet, { width: sheetW, maxWidth: 420, height: sheetH, maxHeight: sheetH }]} testID="calibration-detail-sheet">
          <View style={st.head}>
            <Text style={st.title}>{title}</Text>
            <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel="Done" testID="calibration-detail-done" style={st.done}>
              <Text style={st.doneText}>Done</Text>
            </Pressable>
          </View>
          <ScrollView style={{ flex: 1, minHeight: 0 }} contentContainerStyle={{ paddingBottom: 28 }} keyboardShouldPersistTaps="handled">
            <View style={st.summary} testID="calibration-detail-summary">
              <Row label="Source" value={saved?.source === "local" ? "Local files" : saved?.source === "asiair" ? "ASIAIR" : saved ? "Auto" : "Not set"} />
              <Row label="Filter" value={saved?.filter || "No filter"} />
              <Row label="Capture date" value={status?.capturedLabel || formatCaptureDate(saved?.saved_at) || "—"} />
              <Row label="Files" value={saved?.files?.length ? saved.files.join(", ") : "None yet"} />
            </View>
            {rigId && kind && loaded ? <CalibrationPicker key={`${kind}-${saved?.filter || ""}`} rigId={rigId} kinds={[kind]} initialFilter={saved?.filter || ""} sheet onChange={(next) => { setRows(next); onChange?.(next); }} /> : rigId && kind ? <Text style={st.hint}>Loading calibration…</Text> : <Text style={st.hint}>Save an imaging rig to set calibration sources.</Text>}
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <View style={st.row}>
      <Text style={st.rowLabel}>{label}</Text>
      <Text style={st.rowValue} numberOfLines={2}>{value}</Text>
    </View>
  );
}

const st = themedSheet(() => ({
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", alignItems: "center" },
  sheet: { backgroundColor: phone.surface, borderRadius: 16, padding: 12, borderWidth: 1, borderColor: phone.line, overflow: "hidden" },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginBottom: 8, minHeight: 44 },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 18, flex: 1 },
  done: { minHeight: 44, minWidth: 44, paddingHorizontal: 14, borderRadius: 16, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center" },
  doneText: { color: phone.amberInk, fontFamily: font.b, fontSize: 13 },
  hint: { color: phone.muted, fontFamily: font.r, fontSize: 13, paddingVertical: 12 },
  summary: { backgroundColor: phone.selected, borderRadius: 12, padding: 8, gap: 4, marginBottom: 8 },
  row: { flexDirection: "row", justifyContent: "space-between", gap: 10 },
  rowLabel: { color: phone.muted, fontFamily: font.m, fontSize: 12, width: 92 },
  rowValue: { color: phone.ink, fontFamily: font.sb, fontSize: 12, flex: 1, textAlign: "right" },
}));
