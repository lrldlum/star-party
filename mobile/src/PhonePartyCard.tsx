// Template C party artwork: featured 96×96 block, 150×150 album covers, frosted badges, compact Join / Reserve pills.
import { Image as ExpoImage } from "expo-image";
import { useEffect, useState } from "react";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { getServer } from "./api";
import type { PartySummary } from "./parties";
import { partyTitle } from "./parties";
import { partyPhase } from "./partyUtils";
import { font } from "./theme";
import { framingLabel } from "./plainLanguage";
import { currentPlainLanguage } from "./plainLanguageStore";
import { cardArt, cardArtKey } from "./v5/art";
import { hitSlopFor, phone, tabular } from "./phoneTokens";
import { formatStartsAt, sessionStartIso } from "./partySchedule";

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
  if (phase === "live") return { key: "live" as const, label: "LIVE" };
  if (phase === "voting") return { key: "voting" as const, label: "Voting" };
  return { key: "idle" as const, label: "Idle" };
}

export function partyAction(party: PhoneParty, mine: boolean) {
  if (mine || party.is_member) return "Resume";
  if (party.status === "live" || party.status === "voting") return "Join";
  if (sessionStartIso(party)) return "Reserve";
  return "View";
}

export function PhonePartyCard({
  party, mine, onPrimary, onView, onRsvp, testID, variant = "album",
}: {
  party: PhoneParty;
  mine: boolean;
  onPrimary: () => void;
  onView: () => void;
  onRsvp?: () => void;
  testID?: string;
  variant?: "tile" | "hero" | "row" | "featured" | "album";
}) {
  const title = partyTitle(party);
  const target = party.target?.name || "";
  const fallback = cardArt[cardArtKey(target, title, party.name)];
  const status = statusOf(party);
  const members = party.member_count ?? party.members?.length ?? 0;
  const rigs = party.members?.filter((row) => row.shooting).length ?? 0;
  const accepted = party.stack?.accepted_count ?? 0;
  const exposure = party.stack?.total_exposure ?? 0;
  const action = partyAction(party, mine);
  const starts = formatStartsAt(sessionStartIso(party));
  const rsvps = party.rsvp_count ?? 0;
  const id = testID ?? `party-card-${party.id}`;
  const [server, setServer] = useState("");
  useEffect(() => { getServer().then(setServer).catch(() => {}); }, []);
  const preview = party.stack?.preview_url && server ? { uri: server + party.stack.preview_url } : null;
  const slop = hitSlopFor(24, Platform.OS);
  const joinLabel = mine || party.is_member ? action : (action === "Join" ? "Join as Rig" : action);

  if (variant === "featured" || variant === "hero") {
    return (
      <View style={styles.featured} testID={id}>
        <Pressable onPress={onView} accessibilityRole="button">
          <ExpoImage source={preview ?? fallback} contentFit="cover" style={styles.featuredArt} />
        </Pressable>
        <View style={{ flex: 1, minWidth: 0, gap: 6 }}>
          <Text style={styles.eyebrow}>{status.key === "live" ? "LIVE NOW" : starts || "STAR PARTY"}</Text>
          <Text style={styles.featuredTitle} numberOfLines={2}>{title}</Text>
          <Text style={[styles.meta, tabular]}>{rigs} rigs · {hours(exposure)} · {accepted} accepted</Text>
          <View style={styles.featuredActions}>
            <Pressable style={styles.joinRig} onPress={onPrimary} hitSlop={slop} accessibilityRole="button" accessibilityLabel={joinLabel} testID={`${id}-primary`}>
              <Text style={styles.joinRigText}>{joinLabel}</Text>
            </Pressable>
            <Pressable style={styles.watch} onPress={onView} hitSlop={slop} accessibilityRole="button" accessibilityLabel="Watch" testID={`${id}-view`}>
              <Text style={styles.watchText}>Watch</Text>
            </Pressable>
            {onRsvp ? (
              <Pressable style={styles.watch} onPress={onRsvp} hitSlop={slop} accessibilityRole="button" accessibilityLabel={party.my_rsvp ? "Cancel RSVP" : "RSVP"} testID={`${id}-rsvp`}>
                <Text style={styles.watchText}>{party.my_rsvp ? "Going" : "RSVP"}</Text>
              </Pressable>
            ) : null}
          </View>
        </View>
      </View>
    );
  }

  return (
    <View style={styles.album} testID={id}>
      <Pressable onPress={onView} style={styles.albumArt} accessibilityRole="button">
        <ExpoImage source={preview ?? fallback} contentFit="cover" style={StyleSheet.absoluteFill} />
        <View style={[styles.badge, status.key === "live" && styles.badgeLive]}>
          <Text style={styles.badgeText}>{status.label}</Text>
        </View>
        <View style={styles.badgeRight}>
          <Text style={[styles.badgeText, tabular]}>{rigs || members}</Text>
        </View>
        {starts ? <View style={styles.badgeBottom}><Text style={[styles.badgeText, tabular]}>{starts.replace(/^Starts /, "")}</Text></View> : null}
      </Pressable>
      <Text style={styles.albumTitle} numberOfLines={1}>{title}</Text>
      <Text style={styles.meta} numberOfLines={1}>{target || "Target pending"}</Text>
      {starts ? <Text style={[styles.meta, tabular]} testID={`${id}-starts`}>{starts}</Text> : null}
      <View style={styles.albumActions}>
        <Pressable style={styles.albumJoin} onPress={onPrimary} hitSlop={slop} accessibilityRole="button" accessibilityLabel={action} testID={`${id}-primary`}>
          <Text style={styles.albumJoinText}>{action}</Text>
        </Pressable>
        <Pressable onPress={onView} hitSlop={slop} accessibilityRole="button" accessibilityLabel="View" testID={`${id}-view`}>
          <Text style={styles.viewLink}>View</Text>
        </Pressable>
        {onRsvp ? (
          <Pressable onPress={onRsvp} hitSlop={slop} accessibilityRole="button" accessibilityLabel={party.my_rsvp ? "Cancel RSVP" : "RSVP"} testID={`${id}-rsvp`}>
            <Text style={styles.viewLink}>{party.my_rsvp ? "Going" : "RSVP"}</Text>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  featured: { flexDirection: "row", gap: 12, marginBottom: 18, alignItems: "center" },
  featuredArt: { width: 96, height: 96, borderRadius: 10, backgroundColor: phone.liveCanvas },
  featuredTitle: { color: phone.ink, fontFamily: font.b, fontSize: 18, lineHeight: 22 },
  eyebrow: { color: phone.live, fontFamily: font.b, fontSize: 11, letterSpacing: 0.8 },
  featuredActions: { flexDirection: "row", flexWrap: "wrap", gap: 8, alignItems: "center" },
  joinRig: { height: 30, borderRadius: 15, paddingHorizontal: 12, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center" },
  joinRigText: { color: phone.amberInk, fontFamily: font.b, fontSize: 13 },
  watch: { height: 30, borderRadius: 15, paddingHorizontal: 12, backgroundColor: phone.badge, alignItems: "center", justifyContent: "center" },
  watchText: { color: phone.ink, fontFamily: font.sb, fontSize: 13 },
  album: { width: 150, marginRight: 12 },
  albumArt: { width: 150, height: 150, borderRadius: 10, overflow: "hidden", backgroundColor: phone.liveCanvas },
  badge: { position: "absolute", top: 8, left: 8, height: 20, paddingHorizontal: 7, borderRadius: 10, backgroundColor: phone.badge, alignItems: "center", justifyContent: "center" },
  badgeLive: { backgroundColor: phone.badge },
  badgeRight: { position: "absolute", top: 8, right: 8, height: 20, paddingHorizontal: 7, borderRadius: 10, backgroundColor: phone.badge, alignItems: "center", justifyContent: "center" },
  badgeBottom: { position: "absolute", bottom: 8, left: 8, height: 20, paddingHorizontal: 7, borderRadius: 10, backgroundColor: phone.badge, alignItems: "center", justifyContent: "center" },
  badgeText: { color: phone.ink, fontFamily: font.b, fontSize: 10 },
  albumTitle: { color: phone.ink, fontFamily: font.sb, fontSize: 13, marginTop: 8 },
  meta: { color: phone.muted, fontFamily: font.r, fontSize: 12, marginTop: 2 },
  albumActions: { flexDirection: "row", alignItems: "center", gap: 8, marginTop: 6 },
  albumJoin: { height: 24, borderRadius: 12, paddingHorizontal: 10, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center" },
  albumJoinText: { color: phone.amberInk, fontFamily: font.b, fontSize: 12 },
  viewLink: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
});
