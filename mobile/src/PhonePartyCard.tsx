// Full-width iPhone party card matching Windows 1.0.3.4 Star Parties.
import { Image as ExpoImage } from "expo-image";
import { Pressable, StyleSheet, Text, View } from "react-native";
import type { PartySummary } from "./parties";
import { partyTitle } from "./parties";
import { partyPhase } from "./partyUtils";
import { font } from "./theme";
import { framingLabel } from "./plainLanguage";
import { currentPlainLanguage } from "./plainLanguageStore";
import { cardArt, cardArtKey } from "./v5/art";
import { phone, phoneType } from "./phoneTokens";
import { formatStartsAt, sessionStartIso } from "./partySchedule";
import { themedSheet } from "./themedStyles";

export type PhoneParty = PartySummary & {
  distance_band_miles?: number | null;
  compatible?: boolean | null;
};

function hours(seconds?: number | null) {
  const value = Number(seconds) || 0;
  if (value < 60) return "0 min";
  const h = value / 3600;
  return h >= 1 ? `${h.toFixed(1)} hr` : `${Math.round(value / 60)} min`;
}

function statusOf(party: PhoneParty) {
  const phase = partyPhase(party);
  if (phase === "live") return { key: "live" as const, label: "Live" };
  if (phase === "voting") return { key: "voting" as const, label: "Voting" };
  return { key: "idle" as const, label: "Idle" };
}

export function partyAction(party: PhoneParty, mine: boolean) {
  if (mine || party.is_member) return "Resume";
  if (party.status === "live" || party.status === "voting") return "Join";
  return "View";
}

export function PhonePartyCard({
  party, mine, onPrimary, onView, onRsvp, testID,
}: {
  party: PhoneParty;
  mine: boolean;
  onPrimary: () => void;
  onView: () => void;
  onRsvp?: () => void;
  testID?: string;
}) {
  const title = partyTitle(party);
  const target = party.target?.name || "";
  const art = cardArt[cardArtKey(target, title, party.name)];
  const status = statusOf(party);
  const members = party.member_count ?? party.members?.length ?? 0;
  const rigs = party.members?.filter((row) => row.shooting).length ?? 0;
  const accepted = party.stack?.accepted_count ?? 0;
  const exposure = party.stack?.total_exposure ?? 0;
  const share = Math.min(100, Math.round((exposure / Math.max(exposure, 4 * 3600)) * 100));
  const action = partyAction(party, mine);
  const distance = party.distance_band_miles;
  const distanceLabel = distance == null ? null : distance > 500 ? "500+ mi" : `Within ${distance} mi`;
  const plain = currentPlainLanguage(party.my_role);
  const compatibleLabel = party.compatible == null ? null : plain ? framingLabel(party.compatible, true) : party.compatible ? "Compatible framing" : "Framing differs";
  const starts = formatStartsAt(sessionStartIso(party));
  const rsvps = party.rsvp_count ?? 0;

  return (
    <View style={styles.card} testID={testID ?? `party-card-${party.id}`}>
      <View style={styles.art}>
        <ExpoImage source={art} contentFit="cover" style={StyleSheet.absoluteFill} />
        <View style={[styles.pill, status.key === "live" && styles.pillLive, status.key === "voting" && styles.pillVote]}>
          <View style={[styles.dot, status.key === "live" && styles.dotLive, status.key === "voting" && styles.dotVote]} />
          <Text style={[styles.pillText, status.key === "live" && styles.pillTextLive]}>{status.label}</Text>
        </View>
      </View>
      <View style={styles.body}>
        <Text style={styles.title}>{title}</Text>
        <Text style={styles.meta}>{target || "Target pending"} · Host {party.host?.display_name ?? "Unknown"}</Text>
        {starts ? <Text style={styles.meta} testID={`${testID ?? `party-card-${party.id}`}-starts`}>{starts}</Text> : null}
        <Text style={styles.meta}>{rigs} active {rigs === 1 ? "rig" : "rigs"} · {members} {members === 1 ? "participant" : "participants"} · {rsvps} RSVP{rsvps === 1 ? "" : "s"}</Text>
        {distanceLabel || compatibleLabel ? (
          <Text style={styles.meta}>{[distanceLabel, compatibleLabel].filter(Boolean).join(" · ")}</Text>
        ) : null}
        <View style={styles.progress} accessibilityLabel={`${hours(exposure)} integration`}>
          <Text style={styles.progressText}>{hours(exposure)} · {accepted} accepted</Text>
          <View style={styles.track}>
            <View style={[styles.fill, { width: `${Math.max(share, accepted ? 8 : 0)}%` }]} />
          </View>
        </View>
        <View style={styles.actions}>
          <Pressable style={styles.primary} onPress={onPrimary} accessibilityRole="button" accessibilityLabel={action} testID={`${testID ?? `party-card-${party.id}`}-primary`}>
            <Text style={styles.primaryText}>{action}</Text>
          </Pressable>
          <Pressable style={styles.secondary} onPress={onView} accessibilityRole="button" accessibilityLabel="View" testID={`${testID ?? `party-card-${party.id}`}-view`}>
            <Text style={styles.secondaryText}>View</Text>
          </Pressable>
          {onRsvp ? (
            <Pressable style={styles.secondary} onPress={onRsvp} accessibilityRole="button" accessibilityLabel={party.my_rsvp ? "Cancel RSVP" : "RSVP"} testID={`${testID ?? `party-card-${party.id}`}-rsvp`}>
              <Text style={styles.secondaryText}>{party.my_rsvp ? "Going" : "RSVP"}</Text>
            </Pressable>
          ) : null}
        </View>
      </View>
    </View>
  );
}

const styles = themedSheet(() => ({
  card: {
    width: "100%",
    backgroundColor: phone.surface,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: phone.line,
    overflow: "hidden",
    marginBottom: 14,
  },
  art: { height: 148, backgroundColor: phone.raised },
  pill: {
    position: "absolute",
    top: 10,
    left: 10,
    minHeight: 28,
    paddingHorizontal: 10,
    borderRadius: 999,
    backgroundColor: "rgba(7,17,27,0.92)",
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  pillLive: { backgroundColor: phone.live },
  pillVote: { backgroundColor: "rgba(7,17,27,0.92)" },
  pillText: { color: phone.ink, fontFamily: font.b, fontSize: 13 },
  pillTextLive: { color: "#fff" },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: "#8EA0B5" },
  dotLive: { backgroundColor: "#fff" },
  dotVote: { backgroundColor: phone.amber },
  body: { padding: 16, gap: 8, backgroundColor: phone.surface },
  title: { color: phone.ink, fontFamily: font.b, ...phoneType.section },
  meta: { color: phone.body, fontFamily: font.r, ...phoneType.body },
  progress: { gap: 6, marginTop: 2 },
  progressText: { color: phone.body, fontFamily: font.m, ...phoneType.support },
  track: { height: 8, borderRadius: 99, backgroundColor: phone.raised, overflow: "hidden" },
  fill: { height: 8, borderRadius: 99, backgroundColor: phone.teal },
  actions: { flexDirection: "row", gap: 10, marginTop: 6 },
  primary: {
    minHeight: 48,
    minWidth: 96,
    paddingHorizontal: 18,
    borderRadius: 12,
    backgroundColor: phone.amber,
    alignItems: "center",
    justifyContent: "center",
  },
  primaryText: { color: phone.canvas, fontFamily: font.b, fontSize: 16 },
  secondary: {
    minHeight: 48,
    minWidth: 88,
    paddingHorizontal: 18,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: phone.teal,
    backgroundColor: phone.surface,
    alignItems: "center",
    justifyContent: "center",
  },
  secondaryText: { color: phone.ink, fontFamily: font.sb, fontSize: 16 },
}));
