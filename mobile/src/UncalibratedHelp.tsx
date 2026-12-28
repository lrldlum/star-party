import { Modal, Pressable, Text, View } from "react-native";
import { ADD_CALIBRATION_FRAMES, UNCALIBRATED_BADGE, UNCALIBRATED_EXPLAIN } from "./uncalibratedCopy";
import { colors, font } from "./theme";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

export function UncalibratedBadge({ onPress, testID = "uncalibrated-badge" }: { onPress: () => void; testID?: string }) {
  return (
    <Pressable
      onPress={onPress}
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={UNCALIBRATED_BADGE}
      style={{ minHeight: 44, justifyContent: "center", paddingHorizontal: 8, borderRadius: 8, backgroundColor: colors.warnBg }}
    >
      <Text style={{ color: colors.warn, fontFamily: font.b, fontSize: 12 }}>{UNCALIBRATED_BADGE}</Text>
    </Pressable>
  );
}

export function UncalibratedHelp({
  visible, onClose, onAdd,
}: {
  visible: boolean;
  onClose: () => void;
  onAdd: () => void;
}) {
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
      <Pressable style={{ flex: 1, backgroundColor: colors.backdrop, justifyContent: "center", padding: 24 }} onPress={onClose}>
        <Pressable
          testID="uncalibrated-help"
          onPress={() => {}}
          style={{ backgroundColor: colors.surf, borderRadius: 16, borderWidth: 1, borderColor: colors.warn, padding: 16, gap: 12 }}
        >
          <Text style={{ color: colors.warn, fontFamily: font.b, fontSize: 16 }}>{UNCALIBRATED_BADGE}</Text>
          <Text testID="uncalibrated-explain" style={{ color: colors.ink, fontFamily: font.r, fontSize: 15, lineHeight: 21 }}>{UNCALIBRATED_EXPLAIN}</Text>
          <Pressable
            testID="uncalibrated-add-calibration"
            accessibilityRole="button"
            onPress={onAdd}
            style={{ minHeight: 44, borderRadius: 12, backgroundColor: colors.accBg, alignItems: "center", justifyContent: "center" }}
          >
            <Text style={{ color: colors.acc, fontFamily: font.b, fontSize: 15 }}>{ADD_CALIBRATION_FRAMES}</Text>
          </Pressable>
          <Pressable onPress={onClose} style={{ minHeight: 44, alignItems: "center", justifyContent: "center" }}>
            <Text style={{ color: colors.ink2, fontFamily: font.sb, fontSize: 14 }}>Close</Text>
          </Pressable>
        </Pressable>
      </Pressable>
    </Modal>
  );
}
