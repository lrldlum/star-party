// Live → Calibration Select sheet: opens the real file picker / calibration upload flow
// for one frame kind, including when masters are already Ready.
import { Modal, Pressable, ScrollView, Text, View, useWindowDimensions } from "react-native";
import { CalibrationPicker } from "./CalibrationPicker";
import type { CalibrationKind } from "./asiair/names";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";
import { usePhoneInsets } from "./PhoneTabBar";

const TITLES: Record<CalibrationKind, string> = {
  dark: "Master Dark",
  flat: "Master Flat",
  bias: "Master Bias",
  darkflat: "Dark Flats",
};

export function LiveCalibrationPicker({
  visible, kind, rigId, onClose, onChange,
}: {
  visible: boolean;
  kind: CalibrationKind | null;
  rigId: number | null;
  onClose: () => void;
  onChange?: () => void;
}) {
  const { width, height } = useWindowDimensions();
  const ins = usePhoneInsets();
  const sheetH = Math.max(220, height - Math.max(12, ins.top) - Math.max(12, ins.bottom));
  const sheetW = Math.max(280, Math.round(width * 0.5));
  return (
    <Modal
      visible={visible && !!kind}
      transparent
      animationType="fade"
      onRequestClose={onClose}
      supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}
    >
      <View style={[st.scrim, { paddingTop: Math.max(8, ins.top), paddingBottom: Math.max(8, ins.bottom), paddingLeft: Math.max(8, ins.left), paddingRight: Math.max(8, ins.right) }]}>
        <View style={[st.sheet, { width: sheetW, maxWidth: "50%", height: sheetH, maxHeight: sheetH }]} testID="live-cal-picker">
          <View style={st.head}>
            <Text style={st.title}>{kind ? TITLES[kind] : "Calibration"}</Text>
            <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel="Done" testID="live-cal-picker-close" style={{ minHeight: 44, minWidth: 44, justifyContent: "center" }}>
              <Text style={st.close}>Done</Text>
            </Pressable>
          </View>
          <ScrollView style={{ flex: 1, minHeight: 0 }} contentContainerStyle={{ paddingBottom: 16 }} keyboardShouldPersistTaps="handled">
            {rigId && kind ? (
              <CalibrationPicker rigId={rigId} kinds={[kind]} onChange={() => onChange?.()} />
            ) : (
              <Text style={st.hint}>Save an imaging rig to select calibration frames.</Text>
            )}
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const st = themedSheet(() => ({
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", alignItems: "center" },
  sheet: { backgroundColor: phone.surface, borderRadius: 14, padding: 10, borderWidth: 1, borderColor: phone.line, overflow: "hidden" },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginBottom: 8 },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 16 },
  close: { color: phone.teal, fontFamily: font.b, fontSize: 13 },
  hint: { color: phone.muted, fontFamily: font.r, fontSize: 13, paddingVertical: 12 },
}));
