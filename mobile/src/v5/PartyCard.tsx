// v5 party art card (03a): 176 pt, radius 22, baked-scrim catalogue art, glass chips top-left, name + target · host
// bottom-left, avatar stack bottom-right. `compact` = the 120 pt version used on Join / Vote.
import { Image as ExpoImage } from "expo-image";
import { Pressable, StyleSheet, Text, View } from "react-native";
import type { PartySummary } from "../parties";
import { partyTitle } from "../parties";
import { colors, font } from "../theme";
import { cardArt, cardArtKey } from "./art";

function hours(sec?: number) {
  const h = (sec ?? 0) / 3600;
  return h >= 0.05 ? `${h.toFixed(1)} h` : null;
}

export function PartyCard({ p, onPress, compact, cta, testID }: { p: PartySummary; onPress: () => void; compact?: boolean; cta?: string; testID?: string }) {
  const art = cardArt[cardArtKey(p.target?.name, p.name, (p as any).nominations?.[0]?.name)];
  const subs = p.stack?.accepted_count ?? 0;
  const h = hours(p.stack?.total_exposure);
  const members = p.members ?? [];
  const height = compact ? 120 : 176;
  return (
    <Pressable onPress={onPress} style={({ pressed }) => [s.card, { height }, pressed && { transform: [{ scale: 0.985 }] }]} testID={testID} accessibilityRole="button"
      accessibilityLabel={`${partyTitle(p)}, ${p.status === "live" ? "live" : p.status}, host ${p.host?.display_name ?? "unknown"}`}>
      <ExpoImage source={art} contentFit="cover" style={StyleSheet.absoluteFill} />
      <View style={s.chips}>
        <View style={s.chip}>
          {p.status === "live" ? <View style={s.liveDot} /> : null}
          <Text style={s.chipText}>{p.status === "live" ? "LIVE" : p.status === "voting" ? "VOTING" : "ENDED"}</Text>
        </View>
        <View style={s.chip}><Text style={s.chipText}>{subs} {subs === 1 ? "sub" : "subs"}{h ? ` · ${h}` : ""}</Text></View>
        {p.is_member ? <View style={[s.chip, { borderColor: "rgba(98,214,190,0.5)" }]}><Text style={[s.chipText, { color: colors.acc }]}>YOU’RE IN</Text></View> : null}
      </View>
      <View style={s.bottom}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={[s.name, compact && { fontSize: 17 }]} numberOfLines={1}>{partyTitle(p)}</Text>
          <Text style={s.meta} numberOfLines={1}>
            {p.name && p.target?.name ? `${p.target.name} · ` : ""}Host {p.host?.display_name ?? "?"} · {p.member_count ?? members.length ?? 1} {(p.member_count ?? 1) === 1 ? "member" : "members"}
          </Text>
        </View>
        {cta ? (
          <View style={s.cta}><Text style={s.ctaText}>{cta}</Text></View>
        ) : members.length ? (
          <View style={s.avatars}>
            {members.slice(0, 4).map((m, i) => (
              <View key={m.id} style={[s.avatar, { marginLeft: i ? -8 : 0, backgroundColor: m.is_host ? colors.pri : colors.surf3 }]}>
                <Text style={[s.avatarText, m.is_host && { color: colors.priInk }]}>{(m.display_name || "?").slice(0, 1).toUpperCase()}</Text>
              </View>
            ))}
          </View>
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
  avatars: { flexDirection: "row" },
  avatar: { width: 26, height: 26, borderRadius: 13, borderWidth: 2, borderColor: colors.surf2, alignItems: "center", justifyContent: "center" },
  avatarText: { color: colors.ink, fontSize: 11, fontFamily: font.b },
  cta: { height: 32, borderRadius: 16, backgroundColor: colors.pri, paddingHorizontal: 14, alignItems: "center", justifyContent: "center" },
  ctaText: { color: colors.priInk, fontSize: 13, fontFamily: font.b },
});
