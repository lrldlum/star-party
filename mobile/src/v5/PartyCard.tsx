import { useState } from "react";
import { usePartyThumbnail } from "../partyThumbnail";
// v5 party art card (03a): 176 pt, radius 22, baked-scrim catalogue art, glass chips top-left, name + target · host
// bottom-left, avatar stack bottom-right. `compact` = the 120 pt version used on Join / Vote.
import { Image as ExpoImage } from "expo-image";
import { Pressable, StyleSheet, Text, View } from "react-native";
import type { PartyMemberInfo, PartySummary } from "../parties";
import { AvatarStack } from "../AvatarStack";
import { partyTitle } from "../parties";
import { partyPhase } from "../partyUtils";
import { colors, font } from "../theme";
import { cardArt, cardArtKey } from "./art";

function hours(sec?: number) {
  const h = (sec ?? 0) / 3600;
  return h >= 0.05 ? `${h.toFixed(1)} h` : null;
}

export function PartyCard({ p, onPress, compact, cta, onMember, testID }: { p: PartySummary; onPress: () => void; compact?: boolean; cta?: string; onMember?: (m: PartyMemberInfo) => void; testID?: string }) {
  const art = cardArt[cardArtKey(p.target?.name, p.name, (p as any).nominations?.[0]?.name)];
  const photo = usePartyThumbnail(p.thumbnail_url);
  const [failed, setFailed] = useState<string>();
  const subs = p.stack?.accepted_count ?? 0;
  const h = hours(p.stack?.total_exposure);
  const members = p.members ?? [];
  // SPEC 1.2: the member row is its own line under the meta (full cards with members), so the card grows by 44 pt
  const row = !compact && !cta && members.length > 0;
  const height = compact ? 120 : row ? 206 : 176;
  return (
    <Pressable onPress={onPress} style={({ pressed }) => [s.card, { height }, pressed && { transform: [{ scale: 0.985 }] }]} testID={testID} accessibilityRole="button"
      accessibilityLabel={`${partyTitle(p)}, ${partyPhase(p) === "live" ? "live" : partyPhase(p)}, host ${p.host?.display_name ?? "unknown"}`}>
      <ExpoImage source={art} contentFit="cover" style={StyleSheet.absoluteFill} />
      {photo && photo.uri !== failed ? (
        <ExpoImage source={photo} contentFit="cover" style={StyleSheet.absoluteFill}
          cachePolicy="none" onError={() => setFailed(photo.uri)} testID="live-stack-thumbnail" />
      ) : null}
      <View style={s.chips}>
        <View style={s.chip}>
          {partyPhase(p) === "live" ? <View style={s.liveDot} /> : null}
          <Text style={s.chipText}>{partyPhase(p) === "live" ? "LIVE" : partyPhase(p) === "voting" ? "VOTING" : "ENDED"}</Text>
        </View>
        <View style={s.chip}><Text style={s.chipText}>{subs} {subs === 1 ? "sub" : "subs"}{h ? ` · ${h}` : ""}</Text></View>
        {p.is_member ? <View style={[s.chip, { borderColor: "rgba(61,130,115,0.5)" }]}><Text style={[s.chipText, { color: colors.acc }]}>YOU’RE IN</Text></View> : null}
      </View>
      <View style={s.bottom}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={[s.name, compact && { fontSize: 17 }]} numberOfLines={1}>{partyTitle(p)}</Text>
          <Text style={s.meta} numberOfLines={1}>
            {p.name && p.target?.name ? `${p.target.name} · ` : ""}Host {p.host?.display_name ?? "?"} · {p.member_count ?? members.length ?? 1} {(p.member_count ?? 1) === 1 ? "member" : "members"}
          </Text>
          {row ? <AvatarStack members={members} onMember={onMember} testID={`${testID ?? "party"}-members`} /> : null}
        </View>
        {cta ? (
          <View style={s.cta}><Text style={s.ctaText}>{cta}</Text></View>
        ) : null}
      </View>
    </Pressable>
  );
}

const s = StyleSheet.create({
  card: { borderRadius: 22, overflow: "hidden", backgroundColor: colors.surf, marginBottom: 12, borderWidth: 1, borderColor: colors.hair },
  chips: { position: "absolute", top: 12, left: 12, right: 12, flexDirection: "row", gap: 6, flexWrap: "wrap" },
  chip: { height: 26, borderRadius: 13, backgroundColor: "rgba(3,6,11,0.55)", borderWidth: 1, borderColor: "rgba(255,255,255,0.14)", paddingHorizontal: 10, flexDirection: "row", alignItems: "center", gap: 5 },
  chipText: { color: colors.ink, fontSize: 12, fontFamily: font.b },
  liveDot: { width: 6, height: 6, borderRadius: 3, backgroundColor: colors.live },
  bottom: { position: "absolute", left: 16, right: 14, bottom: 14, flexDirection: "row", alignItems: "flex-end", gap: 10 },
  name: { color: "#fff", fontSize: 20, fontFamily: font.b },
  meta: { color: colors.ink2, fontSize: 13, fontFamily: font.r, marginTop: 2 },
  cta: { height: 32, borderRadius: 16, backgroundColor: colors.pri, paddingHorizontal: 14, alignItems: "center", justifyContent: "center" },
  ctaText: { color: colors.priInk, fontSize: 13, fontFamily: font.b },
});
