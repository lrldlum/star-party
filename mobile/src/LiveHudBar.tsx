// Live dashboard top bar: Home, Settings, Full screen, Collect from rig.
import { Pressable, Text, View, useWindowDimensions } from "react-native";
import { Icon } from "./v5/ui";
import { colors, font } from "./theme";
import { phoneHudPad } from "./phoneRail";
import { COLLECT_IMAGES_LABEL } from "./partyContribute";

export const LIVE_HUD_COMPACT_WIDTH = 740;

function HudAction({
  icon, label, onPress, testID, accessibilityLabel, compact, accent,
}: {
  icon: "back" | "more" | "expand" | "upload";
  label: string;
  onPress: () => void;
  testID: string;
  accessibilityLabel: string;
  compact: boolean;
  accent?: boolean;
}) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      testID={testID}
      style={{
        minHeight: 44,
        minWidth: 44,
        paddingHorizontal: compact ? 8 : 10,
        borderRadius: 12,
        flexDirection: "row",
        alignItems: "center",
        justifyContent: "center",
        gap: 6,
      }}
    >
      <Icon name={icon} size={18} color={accent ? colors.acc : colors.ink} />
      {compact ? null : (
        <Text style={{ color: accent ? colors.acc : colors.ink, fontFamily: font.b, fontSize: 13 }}>{label}</Text>
      )}
    </Pressable>
  );
}

export function LiveHudBar({
  leftInset, rightInset, onHome, onSettings, onFull, onCollect,
}: {
  leftInset: number;
  rightInset: number;
  onHome: () => void;
  onSettings: () => void;
  onFull: () => void;
  onCollect: () => void;
}) {
  const { width } = useWindowDimensions();
  const compact = width < LIVE_HUD_COMPACT_WIDTH;
  return (
    <View
      style={{
        minHeight: 44,
        flexDirection: "row",
        alignItems: "center",
        paddingLeft: phoneHudPad(leftInset),
        paddingRight: phoneHudPad(rightInset),
        gap: 4,
        borderBottomWidth: 1,
        borderBottomColor: colors.line,
        backgroundColor: colors.bg,
      }}
      testID="live-hud-top"
    >
      <HudAction icon="back" label="Home" onPress={onHome} testID="live-hud-back" accessibilityLabel="Home" compact={compact} />
      <View style={{ flex: 1 }} />
      <HudAction icon="more" label="Settings" onPress={onSettings} testID="live-hud-settings" accessibilityLabel="Settings" compact={compact} />
      <HudAction icon="expand" label="Full screen" onPress={onFull} testID="live-hud-fullscreen" accessibilityLabel="Full screen" compact={compact} accent />
      <HudAction icon="upload" label="Collect from rig" onPress={onCollect} testID="live-hud-collect" accessibilityLabel={COLLECT_IMAGES_LABEL} compact={compact} accent />
    </View>
  );
}
