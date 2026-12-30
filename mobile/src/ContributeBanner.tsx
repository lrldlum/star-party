import { Pressable, Text, View } from "react-native";
import { COLLECT_IMAGES_HOWTO, COLLECT_IMAGES_LABEL, type ContributeWarning } from "./partyContribute";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

export function ContributeBanner({
  warning, onCollect, showCollect,
}: {
  warning: ContributeWarning;
  onCollect?: () => void;
  showCollect?: boolean;
}) {
  if (!warning.show) return null;
  return (
    <View style={styles.banner} testID="contribute-warning" accessibilityRole="alert" accessibilityLabel={`${warning.title}. ${warning.body}`}>
      <Text style={styles.title} testID="contribute-warning-title">{warning.title}</Text>
      <Text style={styles.body} testID="contribute-warning-body">{warning.body}</Text>
      {showCollect && onCollect ? (
        <View style={styles.ctaBlock}>
          <Pressable style={styles.cta} onPress={onCollect} testID="collect-images" accessibilityRole="button" accessibilityLabel={COLLECT_IMAGES_LABEL}>
            <Text style={styles.ctaText}>{COLLECT_IMAGES_LABEL}</Text>
          </Pressable>
          <Text style={styles.howto} testID="collect-images-howto">{COLLECT_IMAGES_HOWTO}</Text>
        </View>
      ) : null}
    </View>
  );
}

export function CollectImagesHowto() {
  return <Text style={styles.howto} testID="collect-images-howto">{COLLECT_IMAGES_HOWTO}</Text>;
}

const styles = themedSheet(() => ({
  banner: {
    borderRadius: 14,
    borderWidth: 1,
    borderColor: "rgba(246,203,98,0.55)",
    backgroundColor: colors.warnBg,
    paddingHorizontal: 14,
    paddingVertical: 12,
    gap: 6,
  },
  title: { color: colors.warn, fontFamily: font.sb, fontSize: 15, lineHeight: 20 },
  body: { color: colors.ink, fontFamily: font.r, fontSize: 13.5, lineHeight: 19 },
  ctaBlock: { gap: 6, marginTop: 4 },
  cta: {
    minHeight: 34,
    height: 34,
    borderRadius: 17,
    backgroundColor: colors.pri,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: 16,
  },
  ctaText: { color: colors.priInk, fontFamily: font.b, fontSize: 14 },
  howto: { color: colors.ink2, fontFamily: font.r, fontSize: 12.5, lineHeight: 17 },
}));
