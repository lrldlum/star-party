// Generic optical-train glyphs. Captions always come from the active rig; empty slots stay unlabeled with real hardware.
import { Platform, Pressable, Text, View } from "react-native";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";

export type TrainSlot = {
  key: string;
  title: string;
  line: string;
  spec: string;
  dim?: boolean;
};

function Glyph({ kind, dim }: { kind: string; dim?: boolean }) {
  const stroke = dim ? phone.muted : phone.teal;
  const fill = dim ? "transparent" : phone.selected;
  if (Platform.OS === "web") {
    const { unstable_createElement } = require("react-native-web") as { unstable_createElement: (...args: unknown[]) => ReturnType<typeof View> };
    const paths: Record<string, string> = {
      telescope: "M3 15.5 16 8l2.2 1.2L8 18.5H3v-3zm11.2-8.2 5.3-3 1.3 2.2-5.4 3.1-1.2-2.3zM7 19h7v1.6H7z",
      camera: "M8 7h8l1.2 2H20v9H4V9h2.8L8 7zm4 3.2a3.3 3.3 0 1 0 0 6.6 3.3 3.3 0 0 0 0-6.6z",
      filter: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zm0 3a5.5 5.5 0 1 1 0 11 5.5 5.5 0 0 1 0-11zm0 3.2a2.3 2.3 0 1 0 0 4.6 2.3 2.3 0 0 0 0-4.6z",
      mount: "M11 3.5h2v5.2l4.8 2.2-.8 1.8-4-1.8V20h-2v-8.1l-4 1.8-.8-1.8 4.8-2.2V3.5z",
      controller: "M5 6.5h14v11H5v-11zm2 2v7h10v-7H7zm2 2h2v3H9v-3zm4 0h2v3h-2v-3z",
      computer: "M5 6.5h14v11H5v-11zm2 2v7h10v-7H7zm2 2h2v3H9v-3zm4 0h2v3h-2v-3z",
      rotator: "M12 4a8 8 0 1 1-7.2 4.5M12 4l-2.4 2.2M12 4l2.2 2.4",
    };
    return unstable_createElement("svg", {
      width: 36, height: 36, viewBox: "0 0 24 24", fill: "none", stroke, strokeWidth: 1.6, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true,
      children: unstable_createElement("path", { d: paths[kind] || paths.controller, fill }),
    });
  }
  return (
    <View style={[glyph.box, { borderColor: stroke, opacity: dim ? 0.45 : 1 }]}>
      <View style={[glyph.mark, { backgroundColor: stroke }]} />
    </View>
  );
}

export function OpticalTrain({ slots, onPress }: { slots: TrainSlot[]; onPress: (key: string) => void }) {
  return (
    <View style={styles.row} testID="optical-train">
      {slots.map((slot, index) => (
        <View key={slot.key} style={styles.slotWrap}>
          {index > 0 ? <View style={[styles.connector, slot.dim && { opacity: 0.35 }]} /> : null}
          <Pressable
            onPress={() => onPress(slot.key)}
            style={[styles.slot, slot.dim && { opacity: 0.45 }]}
            accessibilityRole="button"
            accessibilityLabel={`${slot.title}: ${slot.line}`}
            testID={`optical-${slot.key}`}
          >
            <Text style={styles.slotLabel} numberOfLines={1}>{slot.title}</Text>
            <View style={slot.dim && slot.key === "rotator" ? styles.optionalSlot : undefined}>
              <Glyph kind={slot.key} dim={slot.dim} />
            </View>
            <Text style={styles.caption} numberOfLines={1}>{slot.line}</Text>
            <Text style={styles.spec} numberOfLines={1}>{slot.spec}</Text>
          </Pressable>
        </View>
      ))}
    </View>
  );
}

const glyph = themedSheet(() => ({
  box: { width: 36, height: 36, borderRadius: 8, borderWidth: 1.5, alignItems: "center", justifyContent: "center" },
  mark: { width: 14, height: 8, borderRadius: 2 },
}));

const styles = themedSheet(() => ({
  row: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", minHeight: 120, paddingHorizontal: 4 },
  slotWrap: { flex: 1, flexDirection: "row", alignItems: "center", minWidth: 0 },
  connector: { width: 16, height: 2, backgroundColor: phone.teal, marginBottom: 28 },
  slot: { flex: 1, minWidth: 0, alignItems: "center", gap: 4 },
  optionalSlot: { borderWidth: 1, borderStyle: "dashed", borderColor: phone.muted, borderRadius: 10, padding: 6 },
  slotLabel: { color: phone.muted, fontFamily: font.sb, fontSize: 10, textAlign: "center" },
  caption: { color: phone.ink, fontFamily: font.sb, fontSize: 11, textAlign: "center" },
  spec: { color: phone.muted, fontFamily: font.r, fontSize: 10, textAlign: "center" },
}));
