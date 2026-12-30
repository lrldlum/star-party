import { Pressable, StyleSheet, Text, View } from "react-native";
import { LIVE_STACK_EXPLAINER, targetBlurb, type TargetFacts } from "./targetBlurb";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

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

const styles = themedSheet(() => ({
  card: {
    backgroundColor: colors.surf,
    borderRadius: 12,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.line,
    padding: 12,
    gap: 8,
  },
  toggle: {
    alignSelf: "flex-start",
    minHeight: 44,
    paddingHorizontal: 12,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: colors.line,
    justifyContent: "center",
  },
  toggleText: { color: colors.acc, fontFamily: font.sb, fontSize: 15 },
  blurb: { color: colors.ink, fontFamily: font.r, fontSize: 15, lineHeight: 21 },
  explainer: { color: colors.ink2, fontFamily: font.r, fontSize: 14, lineHeight: 20 },
}));
