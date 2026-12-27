import { Pressable, StyleSheet, Text, View } from "react-native";
import { LIVE_STACK_EXPLAINER, targetBlurb, type TargetFacts } from "./targetBlurb";
import { font } from "./theme";

export function SpectatorGuide({
  targetName, facts, plain, showToggle, onToggle,
}: {
  targetName?: string | null;
  facts?: TargetFacts | null;
  plain: boolean;
  showToggle: boolean;
  onToggle: (on: boolean) => void;
}) {
  const guide = targetBlurb(targetName, facts);
  return (
    <View style={styles.card} testID="spectator-guide">
      {showToggle ? (
        <Pressable
          onPress={() => onToggle(!plain)}
          style={styles.toggle}
          testID="plain-language-toggle"
          accessibilityRole="switch"
          accessibilityState={{ checked: plain }}
          accessibilityLabel="Plain language"
        >
          <Text style={styles.toggleText}>{plain ? "Plain language: on" : "Plain language: off"}</Text>
        </Pressable>
      ) : null}
      <Text style={styles.blurb} testID="target-blurb">{guide.blurb}</Text>
      <Text style={styles.explainer} testID="live-stack-explainer">{LIVE_STACK_EXPLAINER}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: "rgba(255,255,255,0.04)",
    borderRadius: 12,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "rgba(255,255,255,0.09)",
    padding: 12,
    gap: 8,
  },
  toggle: {
    alignSelf: "flex-start",
    minHeight: 44,
    paddingHorizontal: 12,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.09)",
    justifyContent: "center",
  },
  toggleText: { color: "#62D6BE", fontFamily: font.sb, fontSize: 15 },
  blurb: { color: "#F2F6FC", fontFamily: font.r, fontSize: 15, lineHeight: 21 },
  explainer: { color: "#A8B7CA", fontFamily: font.r, fontSize: 14, lineHeight: 20 },
});
