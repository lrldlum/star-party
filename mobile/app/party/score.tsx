// Screen 23 (SPEC §4.4): one member's score: points, minutes, subs, avg ★, the per-star breakdown, "Sharp for this
// rig" (best sub, FWHM px / ″, HFR, roundness) and every sub (Newest / Best) with its points. Tap a sub for its Details.
import { useLocalSearchParams, useNavigation } from "expo-router";
import { useEffect, useLayoutEffect, useState } from "react";
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api } from "../../src/api";
import { scoreTierRows, sharpLine, stars, subPointsLine, tierSegments, TIER_COLORS } from "../../src/partyFeatures";
import { formatStackWeightPct } from "../../src/stackWeight";
import { RigAvatar } from "../../src/RigAvatar";
import { SubDetails } from "../../src/SubDetails";
import { colors, font } from "../../src/theme";
import { usePartyStack } from "../../src/usePartyStack";
import { Icon } from "../../src/v5/ui";
import { themedSheet } from "../../src/themedStyles";

const time = (iso?: string | null) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "");

export default function Score() {
  const p = useLocalSearchParams<{ party: string; member: string; open?: string }>();
  const nav = useNavigation();
  const ins = useSafeAreaInsets();
  const { server, headers, byId } = usePartyStack(p.party);
  const [sort, setSort] = useState<"newest" | "best">("newest");
  const [d, setD] = useState<any>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [opened, setOpened] = useState(false);
  const sm = d?.summary;
  useLayoutEffect(() => { nav.setOptions({ title: sm ? `${sm.name} · score` : "Score" }); }, [nav, sm?.name]);
  useEffect(() => { api(`/api/parties/${p.party}/leaderboard/${p.member}/subs?sort=${sort}`).then(setD).catch(() => {}); }, [p.party, p.member, sort]);
  useEffect(() => { if (d?.subs?.length && p.open && !opened) { setOpen(d.subs[Number(p.open) || 0]?.id ?? null); setOpened(true); } }, [d, p.open, opened]);
  const mem = byId[String(p.member)];
  const rig = mem?.rig;
  const best = d?.subs ? [...d.subs].sort((a: any, b: any) => (b.stars ?? 0) - (a.stars ?? 0) || (a.fwhm_as ?? 99) - (b.fwhm_as ?? 99))[0] : null;
  const n = d?.subs?.length ?? 0;
  return (
    <View style={st.screen}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: ins.bottom + 24 }}>
        <View style={st.card} testID="score-head">
          <View style={{ flexDirection: "row", gap: 12, alignItems: "center" }}>
            <RigAvatar name={sm?.name ?? ""} photo={rig?.photo} size={52} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                <Text style={st.name}>{sm?.name}</Text>
                {sm?.is_host ? <Text style={st.host}>HOST</Text> : null}
                {sm?.rank ? <Text style={st.rankChip}>#{sm.rank} tonight</Text> : null}
              </View>
              <Text style={st.rig} numberOfLines={1}>{[rig?.camera, rig?.telescope, rig?.image_scale ? `${rig.image_scale.toFixed(2)}″/px` : null].filter(Boolean).join(" · ")}</Text>
            </View>
          </View>
          <Text style={st.pts}>{Math.round(sm?.points ?? 0)} <Text style={st.ptsUnit}>pts</Text>  <Text style={st.meta}>{Math.round(sm?.minutes ?? 0)} min · {sm?.subs ?? 0} subs · avg ★ {sm?.avg_stars?.toFixed(1) ?? "—"}</Text></Text>
          {sm ? <View style={st.bar}>{tierSegments(sm).map((s) => <View key={s.k} style={{ flex: s.frac, backgroundColor: TIER_COLORS[s.k], marginRight: 2 }} />)}</View> : null}
          {sm ? scoreTierRows(sm).map((r) => (
            <View key={r.k} style={st.tierRow}>
              <View style={[st.sq, { backgroundColor: TIER_COLORS[String(r.k)] }]} />
              <Text style={st.tierStars}>{stars(r.k)}</Text>
              <Text style={st.tierLine}>{r.line}</Text>
              <Text style={st.tierPts}>{r.pts} pts</Text>
            </View>
          )) : null}
        </View>

        {d?.sharpness && best ? (
          <View style={[st.card, { flexDirection: "row", gap: 12, marginTop: 12 }]} testID="score-sharp">
            <View style={st.bigThumb}><Image source={{ uri: server + best.thumb_url, headers }} style={StyleSheet.absoluteFill} /><Text style={st.thumbStar}>★ {best.stars}</Text></View>
            <View style={{ flex: 1 }}>
              <Text style={st.sharpTitle}>{best.stars >= 5 ? "Sharp for this rig" : best.stars >= 4 ? "Good for this rig" : "Soft for this rig"}</Text>
              <Text style={st.meta}>Best: sub · {best.minutes} min × {best.stars} = {Math.round(best.points)} pts</Text>
              <Text style={st.sharpBody}>{sharpLine(d.sharpness)}</Text>
            </View>
          </View>
        ) : null}

        <View style={st.listHead}>
          <Text style={st.label}>EVERY SUB · {Math.round(d?.total_points ?? 0)} PTS</Text>
          <View style={st.seg}>
            {(["newest", "best"] as const).map((k) => (
              <Pressable key={k} style={[st.segBtn, sort === k && st.segOn]} onPress={() => setSort(k)} testID={`score-sort-${k}`}><Text style={[st.segText, sort === k && { color: colors.ink }]}>{k === "newest" ? "Newest" : "Best"}</Text></Pressable>
            ))}
          </View>
        </View>
        <View style={[st.card, { padding: 0 }]} testID="score-subs">
          {(d?.subs ?? []).map((s: any, i: number) => (
            <View key={s.id} style={st.sep}>
              <Pressable style={st.subRow} onPress={() => setOpen(open === s.id ? null : s.id)} testID={`score-sub-${i}`}>
                <View style={st.thumb}><Image source={{ uri: server + s.thumb_url, headers }} style={StyleSheet.absoluteFill} />{s.stars ? <Text style={st.thumbStar}>★{s.stars}</Text> : null}</View>
                <View style={{ flex: 1 }}>
                  <Text style={st.subTitle}>Sub #{sort === "newest" ? n - i : i + 1} <Text style={st.subTime}>{time(s.time ?? s.received_at)}</Text></Text>
                  <Text style={st.subPts}>{subPointsLine(s).replace(/= (\d+) pts$/, "= ")}<Text style={{ color: colors.pri, fontFamily: font.b }}>{Math.round(s.points)} pts</Text></Text>
                </View>
                <Text style={st.weightPill} testID={`score-stack-weight-${i}`}>Stack weight {formatStackWeightPct(s)}</Text>
                <Icon name={open === s.id ? "chevu" : "chev"} size={14} color={colors.ink3} />
              </Pressable>
              {open === s.id ? (
                <View style={{ paddingHorizontal: 12, paddingBottom: 8 }}>
                  <SubDetails sub={{ exptime_s: s.exptime_s, filter: s.filter ?? null, gain: s.gain, temp_c: s.temp_c, fwhm_px: s.fwhm_px, fwhm_as: s.fwhm_as, star_count: s.star_count, calibrated: s.calibrated ?? [], offset: s.offset, stack_weight_pct: s.stack_weight_pct, weight_breakdown: s.weight_breakdown }} />
                  {s.why ? <Text style={[st.meta, { marginTop: 6 }]}>{s.why}</Text> : null}
                </View>
              ) : null}
            </View>
          ))}
          <View style={st.total}><Text style={st.meta}>Total · {sm?.subs ?? n} subs · {Math.round(sm?.minutes ?? 0)} min</Text><Text style={[st.tierPts, { color: colors.pri }]}>{Math.round(d?.total_points ?? 0)} pts</Text></View>
        </View>
      </ScrollView>
    </View>
  );
}

const st = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: colors.bg },
  card: { borderRadius: 18, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, padding: 14, overflow: "hidden" },
  name: { color: colors.ink, fontFamily: font.b, fontSize: 19 },
  host: { color: colors.pri, fontFamily: font.b, fontSize: 10.5, borderWidth: 1, borderColor: "rgba(100,77,196,0.6)", borderRadius: 5, paddingHorizontal: 5, overflow: "hidden" },
  rankChip: { color: colors.acc, fontFamily: font.b, fontSize: 11, backgroundColor: colors.accBg, borderRadius: 8, paddingHorizontal: 7, paddingVertical: 2, overflow: "hidden", marginLeft: "auto" },
  rig: { color: colors.ink2, fontFamily: font.r, fontSize: 12.5, marginTop: 2 },
  pts: { color: colors.pri, fontFamily: font.xb, fontSize: 34, marginTop: 10 },
  ptsUnit: { color: colors.ink3, fontFamily: font.sb, fontSize: 14 },
  meta: { color: colors.ink2, fontFamily: font.r, fontSize: 13 },
  bar: { flexDirection: "row", height: 6, borderRadius: 3, overflow: "hidden", backgroundColor: colors.track, marginTop: 8, marginBottom: 6 },
  tierRow: { flexDirection: "row", alignItems: "center", gap: 8, paddingVertical: 4 },
  sq: { width: 8, height: 8, borderRadius: 2 },
  tierStars: { color: colors.pri2, fontSize: 12, width: 74 },
  tierLine: { color: colors.ink2, fontFamily: font.r, fontSize: 13.5, flex: 1 },
  tierPts: { color: colors.ink, fontFamily: font.b, fontSize: 14 },
  bigThumb: { width: 72, height: 72, borderRadius: 12, overflow: "hidden", backgroundColor: colors.surf3 },
  sharpTitle: { color: colors.ink, fontFamily: font.b, fontSize: 16 },
  sharpBody: { color: colors.ink2, fontFamily: font.r, fontSize: 12.5, lineHeight: 17, marginTop: 4 },
  listHead: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginTop: 18, marginBottom: 8 },
  label: { color: colors.ink3, fontFamily: font.b, fontSize: 11.5, letterSpacing: 1.15 },
  seg: { flexDirection: "row", borderRadius: 16, borderWidth: 1, borderColor: colors.line2, padding: 2, backgroundColor: colors.glass },
  segBtn: { height: 28, borderRadius: 14, alignItems: "center", justifyContent: "center", paddingHorizontal: 14 },
  segOn: { backgroundColor: colors.surf3 },
  segText: { color: colors.ink2, fontFamily: font.sb, fontSize: 13 },
  sep: { borderBottomWidth: 1, borderBottomColor: colors.line },
  subRow: { flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 12, paddingVertical: 8 },
  thumb: { width: 40, height: 40, borderRadius: 9, overflow: "hidden", backgroundColor: colors.surf3 },
  thumbStar: { position: "absolute", left: 2, bottom: 2, color: colors.pri2, fontFamily: font.b, fontSize: 9.5, backgroundColor: colors.hud, paddingHorizontal: 3, borderRadius: 4, overflow: "hidden" },
  subTitle: { color: colors.ink, fontFamily: font.b, fontSize: 14.5 },
  subTime: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5 },
  subPts: { color: colors.ink2, fontFamily: font.r, fontSize: 12.5, marginTop: 1 },
  weightPill: { color: colors.pri, fontFamily: font.sb, fontSize: 11, borderWidth: 1, borderColor: colors.line, borderRadius: 999, paddingHorizontal: 7, paddingVertical: 3, overflow: "hidden" },
  total: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingHorizontal: 12, paddingVertical: 12 },
}));
