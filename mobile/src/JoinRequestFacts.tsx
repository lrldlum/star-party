// What the host sees under each pending join request: rating, Bortle, calibration. Real values only; "No data yet" when unknown.
// Same fields and wording on iPhone, web and Windows (docs: /api/parties/{id} -> party.access.join_requests[]).
import { Text, View } from "react-native";
import { joinDarksWarning } from "./partyCalibrationModel";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

export const NO_DATA = "No data yet";

export type JoinRequestInfo = {
  rating?: { star_hours: number; hours: number; avg_stars: number | null; subs: number; label: string } | null;
  bortle?: number | null;
  bortle_source?: string | null;
  calibration?: { known: boolean; flats: boolean | null; darks: boolean | null; bias: boolean | null } | null;
  camera?: string | null;
  darks_warning?: string | null;
};

const SOURCE: Record<string, string> = { estimated: "estimated", manual: "set by them", sqm: "SQM reading" };

export function ratingText(r: JoinRequestInfo["rating"]): string {
  if (!r) return NO_DATA;
  const avg = r.avg_stars != null ? ` · avg ${r.avg_stars}★` : "";
  return `${r.star_hours.toFixed(1)} ★·h · ${r.hours.toFixed(1)} h imaged${avg}`;
}

export function bortleText(p: JoinRequestInfo): string {
  if (p.bortle == null) return NO_DATA;
  const src = p.bortle_source ? SOURCE[p.bortle_source] : null;
  return `Bortle ${p.bortle}${src ? ` · ${src}` : ""}`;
}

export function JoinRequestFacts({ person }: { person: JoinRequestInfo }) {
  const cal = person.calibration;
  const known = !!cal && cal.known;
  const darksWarning = joinDarksWarning(person);
  return (
    <View style={styles.wrap} testID="join-request-facts">
      <View style={styles.row}>
        <Text style={styles.k}>Rating</Text>
        <Text style={[styles.v, !person.rating && styles.none]} testID="jr-rating">{ratingText(person.rating)}</Text>
      </View>
      <View style={styles.row}>
        <Text style={styles.k}>Bortle</Text>
        <Text style={[styles.v, person.bortle == null && styles.none]} testID="jr-bortle">{bortleText(person)}</Text>
      </View>
      <View style={styles.row}>
        <Text style={styles.k}>Calibration</Text>
        {known ? (
          <View style={styles.badges} testID="jr-calibration">
            {([["Flats", cal!.flats], ["Darks", cal!.darks], ["Bias", cal!.bias]] as const).map(([name, on]) => (
              <View key={name} style={[styles.badge, on ? styles.on : styles.off]} testID={`jr-cal-${name.toLowerCase()}`}>
                <Text style={[styles.badgeText, on ? styles.onText : styles.offText]}>{on ? "✓" : "✗"} {name}</Text>
              </View>
            ))}
          </View>
        ) : (
          <Text style={[styles.v, styles.none]} testID="jr-calibration">{NO_DATA}</Text>
        )}
      </View>
      {darksWarning ? <Text style={styles.warn} testID="jr-darks-warning">{darksWarning}</Text> : null}
    </View>
  );
}

const styles = themedSheet(() => ({
  wrap: { marginTop: 8, gap: 6 },
  row: { flexDirection: "row", alignItems: "center", gap: 10, flexWrap: "wrap" },
  k: { color: colors.ink3, fontFamily: font.b, fontSize: 11, letterSpacing: 0.6, width: 82, textTransform: "uppercase" },
  v: { color: colors.ink, fontFamily: font.r, fontSize: 13 },
  none: { color: colors.ink3, fontStyle: "italic" },
  badges: { flexDirection: "row", gap: 6, flexWrap: "wrap" },
  badge: { borderWidth: 1, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3 },
  on: { backgroundColor: colors.accBg, borderColor: colors.acc },
  off: { backgroundColor: "transparent", borderColor: colors.line2 },
  badgeText: { fontFamily: font.b, fontSize: 12 },
  onText: { color: colors.ink },
  offText: { color: colors.ink3 },
  warn: { color: colors.warn, fontFamily: font.r, fontSize: 12, lineHeight: 16 },
}));
