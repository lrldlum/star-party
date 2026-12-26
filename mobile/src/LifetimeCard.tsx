import { Text, View } from "react-native";
import { colors, font } from "./theme";
import { asLifetime, formatAvgStars, formatMinutes, formatPoints, type LifetimeStats } from "./lifetime";
import { themedSheet } from "./themedStyles";

export function LifetimeCard({ stats, testID = "profile-lifetime-card" }: { stats?: Partial<LifetimeStats> | null; testID?: string }) {
  const life = asLifetime(stats);
  return (
    <View style={s.card} testID={testID} accessibilityRole="summary">
      <Text style={s.kicker}>LIFETIME POINTS & STAR QUALITY</Text>
      <View style={s.hero}>
        <View style={s.heroItem}>
          <Text style={s.heroValue} testID="lifetime-points">{formatPoints(life.points)}</Text>
          <Text style={s.heroLabel}>Lifetime points</Text>
        </View>
        <View style={s.heroItem}>
          <Text style={s.heroValue} testID="lifetime-stars">{formatAvgStars(life.avg_stars)}</Text>
          <Text style={s.heroLabel}>Star quality</Text>
        </View>
      </View>
      <View style={s.stats}>
        <Stat value={formatMinutes(life.minutes)} label="Integration" testID="lifetime-minutes" />
        <Stat value={String(life.accepted_frames)} label="Accepted frames" testID="lifetime-frames" />
        <Stat value={String(life.parties_joined)} label="Parties joined" testID="lifetime-joined" />
        <Stat value={String(life.parties_hosted)} label="Parties hosted" testID="lifetime-hosted" />
      </View>
      <Text style={s.note}>Points = minutes × stars on accepted party frames. Star quality is the lifetime average, 1–5★.</Text>
    </View>
  );
}

function Stat({ value, label, testID }: { value: string; label: string; testID: string }) {
  return (
    <View style={s.stat} testID={testID}>
      <Text style={s.statV}>{value}</Text>
      <Text style={s.statL}>{label}</Text>
    </View>
  );
}

const s = themedSheet(() => ({
  card: { backgroundColor: colors.glass2, borderColor: colors.line, borderWidth: 1, borderRadius: 16, padding: 14, marginTop: 12, marginBottom: 4 },
  kicker: { color: colors.ink3, fontFamily: font.b, fontSize: 11, letterSpacing: 1 },
  hero: { flexDirection: "row", gap: 12, marginTop: 10 },
  heroItem: { flex: 1, backgroundColor: colors.field, borderRadius: 14, paddingVertical: 10, paddingHorizontal: 12 },
  heroValue: { color: colors.pri, fontFamily: font.b, fontSize: 26 },
  heroLabel: { color: colors.muted, fontFamily: font.r, fontSize: 12, marginTop: 2 },
  stats: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 10 },
  stat: { flexGrow: 1, flexBasis: "22%", minWidth: 72, backgroundColor: colors.field, borderRadius: 12, padding: 8 },
  statV: { color: colors.ink, fontFamily: font.b, fontSize: 14 },
  statL: { color: colors.muted, fontFamily: font.r, fontSize: 11, marginTop: 2 },
  note: { color: colors.ink3, fontFamily: font.r, fontSize: 12, marginTop: 10, lineHeight: 16 },
}));
