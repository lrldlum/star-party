import { Text, View } from "react-native";
import type { HostReadiness } from "./hostReadiness";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

export function HostReadinessBanner({ readiness }: { readiness: HostReadiness | null }) {
  if (!readiness?.show_warning) return null;
  return (
    <View
      style={[styles.banner, readiness.kind === "incapable" ? styles.bad : styles.warn]}
      testID="host-readiness-warning"
      accessibilityRole="alert"
      accessibilityLabel={`${readiness.title}. ${readiness.body}`}
    >
      <Text style={[styles.title, readiness.kind === "incapable" ? styles.badTitle : styles.warnTitle]} testID="host-readiness-title">
        {readiness.title}
      </Text>
      <Text style={styles.body} testID="host-readiness-body">{readiness.body}</Text>
    </View>
  );
}

export function HostReadinessCallout({ readiness }: { readiness: HostReadiness | null }) {
  if (!readiness?.show_warning) return null;
  return (
    <p className="sb-readiness-warning" role="alert" data-testid="host-readiness-warning" data-kind={readiness.kind}>
      <strong data-testid="host-readiness-title">{readiness.title}</strong>
      <span data-testid="host-readiness-body">{readiness.body}</span>
    </p>
  );
}

const styles = themedSheet(() => ({
  banner: { borderRadius: 14, borderWidth: 1, paddingHorizontal: 14, paddingVertical: 12, gap: 6, marginBottom: 12 },
  warn: { borderColor: "rgba(246,203,98,0.55)", backgroundColor: colors.warnBg },
  bad: { borderColor: colors.errLine, backgroundColor: colors.errBg },
  title: { fontFamily: font.sb, fontSize: 15, lineHeight: 20 },
  warnTitle: { color: colors.warn },
  badTitle: { color: colors.err },
  body: { color: colors.ink, fontFamily: font.r, fontSize: 13.5, lineHeight: 19 },
}));
