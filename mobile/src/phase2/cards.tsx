// Phase 2 presentational cards. One stylesheet so a later mockup pass can restyle them together.
import { Pressable, Text, View } from "react-native";
import { colors, font } from "../theme";
import { themedSheet } from "../themedStyles";

export const WIN_ORDER = "Most votes win. A tie uses the guide score, then the host's pick. A vetoed target cannot win.";
export const ON_TARGET_ARCMIN = 2;

export type ScoreCard = {
  score_alt?: number; score_moon?: number; score_sky?: number; score_filters?: number;
  total?: number | null; average?: number | null; hours_above_30?: number | null;
};

export function offsetBand(arcmin: number | null | undefined): "on" | "near" | "far" | "offline" {
  if (arcmin == null || Number.isNaN(arcmin)) return "offline";
  if (arcmin <= ON_TARGET_ARCMIN) return "on";
  if (arcmin <= 5) return "near";
  return "far";
}

export function ScoreParts({ score }: { score?: ScoreCard | null }) {
  const parts = [
    ["Altitude", score?.score_alt],
    ["Moon", score?.score_moon],
    ["Sky", score?.score_sky],
    ["Filters", score?.score_filters],
  ] as const;
  return (
    <View testID="score-row">
      {parts.map(([label, value]) => (
        <View key={label} style={styles.part}>
          <Text style={styles.partLabel}>{label}</Text>
          <View style={styles.track}><View style={[styles.fill, { width: `${Math.max(0, Math.min(100, ((value ?? 0) / 25) * 100))}%` }]} /></View>
          <Text style={styles.partValue}>{value == null ? "—" : Math.round(value)}</Text>
        </View>
      ))}
      <Text style={styles.total}>{score?.total == null ? "—" : Math.round(score.total)}<Text style={styles.muted}>/100</Text></Text>
    </View>
  );
}

export function TallyBar({ votes, eligible }: { votes: { name: string; votes: number }[]; eligible?: number }) {
  const total = votes.reduce((sum, row) => sum + row.votes, 0);
  return (
    <View testID="vote-tally">
      <View style={styles.tally}>
        {votes.map((row) => (
          <View key={row.name} style={{ flex: row.votes || 0.001, backgroundColor: colors.pri, height: 8 }} />
        ))}
      </View>
      <Text style={styles.muted}>{total} voted{eligible ? ` of ${eligible}` : ""}. {WIN_ORDER}</Text>
    </View>
  );
}

export function FramingLockCard({ framing }: { framing: any }) {
  if (!framing) return null;
  const filters = Array.isArray(framing.filters) ? framing.filters.join(", ") : "";
  return (
    <View style={styles.card} testID="framing-lock">
      <Text style={styles.kicker}>SUGGESTED · NOT A COMMAND</Text>
      <Text style={styles.title}>Framing lock v{framing.version}</Text>
      <Text style={styles.body}>{framing.reference_field} · RA {Number(framing.ra).toFixed(3)}° · Dec {Number(framing.dec).toFixed(3)}°</Text>
      <Text style={styles.body}>Rotation {Number(framing.rotation_deg || 0).toFixed(1)}°{filters ? ` · ${filters}` : ""}{framing.mosaic_tile ? ` · ${framing.mosaic_tile}` : ""}</Text>
      <Text style={styles.muted}>On target within {framing.tolerance_arcmin ?? ON_TARGET_ARCMIN}′. The ASIAIR stays read-only.</Text>
    </View>
  );
}

export function TermsCard({ terms, accepted, onToggle }: { terms: any; accepted?: boolean; onToggle?: () => void }) {
  if (!terms) return null;
  return (
    <View style={styles.card} testID="terms-card">
      <Text style={styles.kicker}>PARTY TERMS</Text>
      {terms.voting_policy ? <Text style={styles.body}>Voting · {terms.voting_policy}</Text> : null}
      {terms.acquisition_policy ? <Text style={styles.body}>Acquisition · {terms.acquisition_policy}</Text> : null}
      {terms.export_policy ? <Text style={styles.body}>Export · {terms.export_policy}</Text> : null}
      <Text style={styles.muted}>{WIN_ORDER} Remote control is off.</Text>
      {onToggle ? (
        <Pressable onPress={onToggle} testID="accept-terms" style={styles.check}>
          <Text style={styles.body}>{accepted ? "☑" : "☐"} I accept these terms</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = themedSheet(() => ({
  card: { backgroundColor: colors.glass2, borderRadius: 16, padding: 12, marginTop: 10, borderWidth: 1, borderColor: colors.line },
  kicker: { color: colors.pri, fontFamily: font.b, fontSize: 11, letterSpacing: 1 },
  title: { color: colors.ink, fontFamily: font.b, fontSize: 18, marginTop: 4 },
  body: { color: colors.ink2, fontFamily: font.r, fontSize: 14, marginTop: 4 },
  muted: { color: colors.ink3, fontFamily: font.r, fontSize: 12, marginTop: 6 },
  part: { flexDirection: "row", alignItems: "center", gap: 8, marginTop: 4 },
  partLabel: { width: 64, color: colors.ink3, fontFamily: font.m, fontSize: 12 },
  partValue: { width: 24, color: colors.ink, fontFamily: font.b, fontSize: 13, textAlign: "right" },
  track: { flex: 1, height: 4, borderRadius: 2, backgroundColor: colors.track },
  fill: { height: 4, borderRadius: 2, backgroundColor: colors.acc },
  total: { color: colors.ink, fontFamily: font.b, fontSize: 18, marginTop: 6 },
  tally: { flexDirection: "row", height: 8, borderRadius: 4, overflow: "hidden", backgroundColor: colors.track, marginTop: 8 },
  check: { marginTop: 8 },
}));
