// Live → Calibration Select sheet: opens the real file picker / calibration upload flow
// for one frame kind, including when masters are already Ready.
import { Modal, Pressable, ScrollView, Text, View, useWindowDimensions } from "react-native";
import { CalibrationPicker } from "./CalibrationPicker";
import type { CalibrationKind } from "./asiair/names";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";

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
  const { height } = useWindowDimensions();
  const sheetH = Math.max(220, height - 16);
  return (
    <Modal
      visible={visible && !!kind}
      transparent
      animationType="fade"
      onRequestClose={onClose}
      supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}
    >
      <View style={st.scrim}>
        <View style={[st.sheet, { height: sheetH, maxHeight: sheetH }]} testID="live-cal-picker">
          <View style={st.head}>
            <Text style={st.title}>{kind ? TITLES[kind] : "Calibration"}</Text>
            <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel="Close calibration picker" testID="live-cal-picker-close">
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
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", paddingHorizontal: 20, paddingVertical: 8 },
  sheet: { backgroundColor: phone.surface, borderRadius: 14, padding: 10, borderWidth: 1, borderColor: phone.line, overflow: "hidden" },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginBottom: 8 },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 16 },
  close: { color: phone.teal, fontFamily: font.b, fontSize: 13 },
  hint: { color: phone.muted, fontFamily: font.r, fontSize: 13, paddingVertical: 12 },
}));
