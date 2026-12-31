// Shared Calibration detail: ~50% landscape width, notch-safe, Done in the top-right.
import { Modal, Pressable, ScrollView, Text, View, useWindowDimensions } from "react-native";
import { CalibrationPicker } from "./CalibrationPicker";
import type { CalibrationKind } from "./asiair/names";
import type { Selection } from "./calibrationSelection";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";
import { usePhoneInsets } from "./PhoneTabBar";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";
import { RIG_CALIBRATION_KINDS } from "./rigCalibrationStatus";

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
  const title = RIG_CALIBRATION_KINDS.find((item) => item.kind === kind)?.title || "Calibration";
  const sheetW = Math.max(280, Math.round(width * 0.5));
  const sheetH = Math.max(220, height - Math.max(12, ins.top) - Math.max(12, ins.bottom));
  return (
    <Modal visible={visible && !!kind} transparent animationType="fade" onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
      <View style={[st.scrim, { paddingTop: Math.max(8, ins.top), paddingBottom: Math.max(8, ins.bottom), paddingLeft: Math.max(8, ins.left), paddingRight: Math.max(8, ins.right) }]}>
        <View style={[st.sheet, { width: sheetW, maxWidth: "50%", height: sheetH, maxHeight: sheetH }]} testID="calibration-detail-sheet">
          <View style={st.head}>
            <Text style={st.title}>{title}</Text>
            <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel="Done" testID="calibration-detail-done" style={st.done}>
              <Text style={st.doneText}>Done</Text>
            </Pressable>
          </View>
          <ScrollView style={{ flex: 1, minHeight: 0 }} contentContainerStyle={{ paddingBottom: 16 }} keyboardShouldPersistTaps="handled">
            {rigId && kind ? <CalibrationPicker rigId={rigId} kinds={[kind]} onChange={onChange} /> : <Text style={st.hint}>Save an imaging rig to set calibration sources.</Text>}
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const st = themedSheet(() => ({
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", alignItems: "center" },
  sheet: { backgroundColor: phone.surface, borderRadius: 14, padding: 12, borderWidth: 1, borderColor: phone.line, overflow: "hidden" },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginBottom: 8, minHeight: 44 },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 16, flex: 1 },
  done: { minHeight: 44, minWidth: 44, paddingHorizontal: 12, borderRadius: 16, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center" },
  doneText: { color: phone.amberInk, fontFamily: font.b, fontSize: 13 },
  hint: { color: phone.muted, fontFamily: font.r, fontSize: 13, paddingVertical: 12 },
}));
