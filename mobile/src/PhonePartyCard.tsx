// Borderless Apple Music album-art tile for Available Star Parties on phone and narrow web.
import { Image as ExpoImage } from "expo-image";
import { Pressable, StyleSheet, Text, View } from "react-native";
import type { PartySummary } from "./parties";
import { partyTitle } from "./parties";
import { partyPhase } from "./partyUtils";
import { font } from "./theme";
import { cardArt, cardArtKey } from "./v5/art";
import { formatStartsAt, sessionStartIso } from "./partySchedule";
import { browseBucket, browseMetaLine, featuredBrowseParty, onlineRigCount, shelfTimeLabel, targetHostLine, tileActionLabel } from "./browseParties";
import { useNightMode } from "./NightMode";
import { useAppearance } from "./Appearance";
import { phone } from "./phoneTokens";
import { themedSheet } from "./themedStyles";

export type PhoneParty = PartySummary & {
  distance_band_miles?: number | null;
  compatible?: boolean | null;
};

export function partyAction(party: PhoneParty, mine: boolean) {
  if (browseBucket(party) === "past" || party.status === "closed" || party.state === "ended") return "View";
  if (mine || party.is_member) return "Resume";
  if (browseBucket(party) === "scheduled") return "Reserve";
  if (party.status === "live" || party.status === "voting") return "Join";
  return "View";
}

export function PhoneBrowseHero({
  parties, fallbackTitle, fallbackSubtitle, onJoin, onView,
}: {
  parties: PhoneParty[];
  fallbackTitle: string;
  fallbackSubtitle: string;
  onJoin?: (party: PhoneParty) => void;
  onView?: (party: PhoneParty) => void;
}) {
  const { night } = useNightMode();
  const { resolved } = useAppearance();
  const featured = featuredBrowseParty(parties) as PhoneParty | undefined;
  const art = featured ? cardArt[cardArtKey(featured.target?.name, partyTitle(featured), featured.name)] : cardArt.m42;
  const live = featured ? partyPhase(featured) === "live" && browseBucket(featured) === "live" : false;
  const ink = night ? "#FF0000" : "#F5F5F7";
  const muted = night ? "#FA0000" : "#8E95A2";
  const amber = night ? "#FF0000" : "#F2A65E";
  const amberInk = night ? "#140000" : "#1a1208";
  return (
    <View style={hero.wrap} testID="browse-hero">
      <ExpoImage source={art} blurRadius={42} contentFit="cover" style={[StyleSheet.absoluteFill, { transform: [{ scale: 1.25 }], opacity: 0.78 }]} />
      <View style={[hero.fade, night && hero.fadeNight]} />
      <View style={hero.tint} pointerEvents="none" />
      <View style={hero.row}>
        <ExpoImage source={art} contentFit="cover" style={[hero.art, night && hero.artNight]} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={[hero.eyebrow, { color: night ? "#FF0000" : "#FF6961" }]}>{live ? "LIVE NOW" : featured ? "STARTING TONIGHT" : "AVAILABLE STAR PARTIES"}</Text>
          <Text style={[hero.title, { color: ink }]} numberOfLines={1}>{featured ? partyTitle(featured) : fallbackTitle}</Text>
          <Text style={[hero.sub, { color: muted }]} numberOfLines={1}>{featured ? targetHostLine(featured) : fallbackSubtitle}</Text>
          {featured ? <Text style={[hero.meta, { color: muted }]} numberOfLines={1}>{browseMetaLine(featured)}</Text> : null}
          {featured ? (
            <View style={hero.actions}>
              <Pressable style={[hero.join, { backgroundColor: amber }]} onPress={() => onJoin?.(featured)} accessibilityRole="button">
                <Text style={[hero.joinText, { color: amberInk }]}>{browseBucket(featured) === "past" ? "View" : featured.is_member || featured.is_host ? "Resume" : "Join as Rig"}</Text>
              </Pressable>
              <Pressable style={[hero.view, night && hero.viewNight]} onPress={() => onView?.(featured)} accessibilityRole="button">
                <Text style={[hero.viewText, { color: ink }]}>Watch Live</Text>
              </Pressable>
            </View>
          ) : null}
        </View>
      </View>
    </View>
  );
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
  const { night } = useNightMode();
  const { resolved } = useAppearance();
  const light = !night && resolved === "light";
  const title = partyTitle(party);
  const target = party.target?.name || "";
  const art = cardArt[cardArtKey(target, title, party.name)];
  const live = partyPhase(party) === "live" && browseBucket(party) === "live";
  const scheduled = browseBucket(party) === "scheduled";
  const action = partyAction(party, mine);
  const starts = formatStartsAt(sessionStartIso(party));
  const rigs = onlineRigCount(party);
  const ink = night ? "#FF0000" : light ? "#1D1D1F" : "#F5F5F7";
  const muted = night ? "#FA0000" : light ? "#6E6E73" : "#8E95A2";
  const amber = night ? "#FF0000" : "#F2A65E";
  const reserve = action === "Reserve";

  return (
    <View style={styles.tile} testID={testID ?? `party-card-${party.id}`}>
      <Pressable onPress={onView} accessibilityRole="button" accessibilityLabel={`${title}, ${targetHostLine(party)}`}>
        <View style={[styles.art, night && styles.artNight]}>
          <ExpoImage source={art} contentFit="cover" style={StyleSheet.absoluteFill} />
          <View style={[styles.bpill, styles.bpillTl, night && styles.bpillNight]} testID={live ? `${testID ?? `party-card-${party.id}`}-live` : undefined}>
            {live ? <View style={[styles.liveDot, night && styles.liveDotNight]} /> : null}
            <Text style={[styles.bpillText, live && { color: night ? "#FF0000" : "#FF6961" }]}>{live ? "LIVE" : shelfTimeLabel(party) || (partyPhase(party) === "voting" ? "Voting" : "Open")}</Text>
          </View>
          <View style={[styles.bpill, styles.bpillBl, night && styles.bpillNight]}>
            <Text style={[styles.bpillText, { color: ink }]}>{live ? `${rigs} ${rigs === 1 ? "rig" : "rigs"}` : scheduled ? "Club night" : `${party.member_count ?? 0} in`}</Text>
          </View>
        </View>
        <Text style={[styles.title, { color: ink }]} numberOfLines={1}>{title}</Text>
        <Text style={[styles.sub, { color: muted }]} numberOfLines={2}>{targetHostLine(party)}</Text>
      </Pressable>
      {starts ? <Text style={[styles.meta, { color: muted }]} testID={`${testID ?? `party-card-${party.id}`}-starts`}>{starts}</Text> : null}
      <View style={styles.foot}>
        <Text style={[styles.meta, { color: muted, flex: 1 }]} numberOfLines={2}>{browseMetaLine(party)}{onRsvp ? ` · ${party.my_rsvp ? "Going" : "RSVP"}` : ""}</Text>
        <Pressable
          style={[styles.join, reserve ? styles.joinNeutral : styles.joinAcc, night && styles.joinNight]}
          onPress={reserve && onRsvp ? onRsvp : onPrimary}
          accessibilityRole="button"
          accessibilityLabel={action}
          testID={reserve ? `${testID ?? `party-card-${party.id}`}-rsvp` : `${testID ?? `party-card-${party.id}`}-primary`}
        >
          <Text style={[styles.joinText, { color: reserve ? ink : amber }]}>{reserve && party.my_rsvp ? "Reserved" : action}</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = themedSheet(() => ({
  tile: { width: "100%", marginBottom: 16 },
  art: {
    width: "100%",
    aspectRatio: 1,
    borderRadius: 10,
    overflow: "hidden",
    backgroundColor: "#000000",
    borderWidth: 1,
    borderColor: "rgba(255,255,255,.10)",
  },
  artNight: { borderColor: "rgba(255,0,0,.28)", backgroundColor: "#140000" },
  bpill: {
    position: "absolute",
    height: 20,
    paddingHorizontal: 7,
    borderRadius: 999,
    backgroundColor: "rgba(10,12,16,.52)",
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
  },
  bpillNight: { backgroundColor: "rgba(20,0,0,.72)" },
  bpillTl: { top: 8, left: 8 },
  bpillBl: { left: 8, bottom: 8 },
  bpillText: { color: "#F5F5F7", fontFamily: font.b, fontSize: 11 },
  liveDot: { width: 7, height: 7, borderRadius: 4, backgroundColor: "#FF453A" },
  liveDotNight: { backgroundColor: "#FF0000" },
  title: { marginTop: 8, fontFamily: font.b, fontSize: 13, fontWeight: "600" },
  sub: { marginTop: 2, fontFamily: font.r, fontSize: 12 },
  meta: { fontFamily: font.r, fontSize: 12, fontVariant: ["tabular-nums"] },
  foot: { marginTop: 6, minHeight: 22, flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  join: { height: 22, borderRadius: 11, paddingHorizontal: 9, alignItems: "center", justifyContent: "center" },
  joinAcc: { backgroundColor: "rgba(242,166,94,.14)", borderWidth: 1, borderColor: "rgba(242,166,94,.28)" },
  joinNeutral: { backgroundColor: phone.selected },
  joinNight: { backgroundColor: "rgba(255,0,0,.16)", borderColor: "rgba(255,0,0,.35)" },
  joinText: { fontFamily: font.b, fontSize: 11, fontWeight: "600" },
}));

const hero = themedSheet(() => ({
  wrap: { marginHorizontal: -12, marginBottom: 8, paddingHorizontal: 12, paddingVertical: 10, overflow: "hidden", minHeight: 112 },
  fade: { ...StyleSheet.absoluteFill, backgroundColor: "rgba(16,18,22,.28)" },
  fadeNight: { backgroundColor: "rgba(16,0,0,.40)" },
  tint: { ...StyleSheet.absoluteFill, backgroundColor: "rgba(242,166,94,.10)" },
  row: { flexDirection: "row", alignItems: "center", gap: 12 },
  art: { width: 80, height: 80, borderRadius: 10, borderWidth: 1, borderColor: "rgba(255,255,255,.12)" },
  artNight: { borderColor: "rgba(255,0,0,.28)" },
  eyebrow: { fontFamily: font.b, fontSize: 11, letterSpacing: 0.6, marginBottom: 4 },
  title: { fontFamily: font.b, fontSize: 18, fontWeight: "700", letterSpacing: -0.4 },
  sub: { marginTop: 2, fontFamily: font.r, fontSize: 12 },
  meta: { marginTop: 2, fontFamily: font.r, fontSize: 11, fontVariant: ["tabular-nums"] },
  actions: { flexDirection: "row", gap: 8, marginTop: 6 },
  join: { height: 28, borderRadius: 14, paddingHorizontal: 13, alignItems: "center", justifyContent: "center" },
  joinText: { fontFamily: font.b, fontSize: 12, fontWeight: "600" },
  view: { height: 28, borderRadius: 14, paddingHorizontal: 13, alignItems: "center", justifyContent: "center", backgroundColor: "rgba(255,255,255,.12)" },
  viewNight: { backgroundColor: "rgba(255,0,0,.12)" },
  viewText: { fontFamily: font.sb, fontSize: 12 },
}));
