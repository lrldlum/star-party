// Party calibration card: check or cross per kind, per camera, and a warning when a set is not enough.
// Shown on the phone live dashboard and the party tools sheet for the host and for members.
import { Text, View } from "react-native";
import { partyCalibrationView, type PartyCalibration } from "./partyCalibrationModel";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

export function PartyCalibrationCard({ calibration }: { calibration?: PartyCalibration | null }) {
  const view = partyCalibrationView(calibration);
  if (!view) return null;
  return (
    <View style={styles.card} testID="party-calibration">
      <Text style={styles.title}>{view.title}</Text>
      {view.banner ? <Text style={styles.banner} testID="party-calibration-banner">{view.banner}</Text> : null}
      {view.empty ? <Text style={styles.empty}>{view.empty}</Text> : null}
      {view.cameras.map((camera) => (
        <View key={camera.camera} style={styles.block} testID={camera.testID}>
          <Text style={styles.camera}>{camera.camera}</Text>
          {camera.reason ? <Text style={styles.reason}>{camera.reason}</Text> : null}
          <View style={styles.kinds}>
            {camera.kinds.map((kind) => (
              <Text key={kind.kind} style={[styles.kind, kind.tone === "ok" ? styles.ok : kind.tone === "bad" ? styles.bad : styles.muted]} testID={kind.testID}>{kind.text}</Text>
            ))}
          </View>
          {camera.lines.map((line) => <Text key={line} style={styles.line}>{line}</Text>)}
        </View>
      ))}
    </View>
  );
}

const styles = themedSheet(() => ({
  card: { marginTop: 14, borderWidth: 1, borderColor: colors.line, borderRadius: 16, padding: 12, backgroundColor: colors.glass2, gap: 10 },
  title: { color: colors.ink, fontFamily: font.b, fontSize: 15 },
  banner: { color: colors.warn, fontFamily: font.sb, fontSize: 13, lineHeight: 18, backgroundColor: colors.warnBg, borderRadius: 12, padding: 10, overflow: "hidden" },
  block: { gap: 4 },
  camera: { color: colors.ink, fontFamily: font.b, fontSize: 14 },
  reason: { color: colors.ink3, fontFamily: font.r, fontSize: 12, lineHeight: 16 },
  kinds: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 2 },
  kind: { borderWidth: 1, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3, overflow: "hidden", fontFamily: font.b, fontSize: 12 },
  ok: { color: colors.ink, backgroundColor: colors.accBg, borderColor: colors.acc },
  bad: { color: colors.warn, backgroundColor: colors.warnBg, borderColor: colors.warn },
  muted: { color: colors.ink3, backgroundColor: "transparent", borderColor: colors.line2 },
  empty: { color: colors.ink3, fontFamily: font.r, fontSize: 13 },
  line: { color: colors.ink2, fontFamily: font.r, fontSize: 12, lineHeight: 16 },
}));
