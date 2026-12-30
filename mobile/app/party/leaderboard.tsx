// Leaderboard (SPEC §4, screens 22, 24, 25): tonight (podium + rows with tier bars, points = minutes × stars) and
// All-time (members of your parties, in hours), with the "How it works" explainer sheet.
import { useLocalSearchParams, useNavigation, useRouter } from "expo-router";
import { useEffect, useLayoutEffect, useState } from "react";
import { Modal, Pressable, ScrollView, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api } from "../../src/api";
import { boardFoot, EXPLAINER, podium, stars, thousands, tierChips, tierSegments, TIER_COLORS, type BoardRow } from "../../src/partyFeatures";
import { RigAvatar } from "../../src/RigAvatar";
import { colors, font } from "../../src/theme";
import { AppearanceToggle } from "../../src/Appearance";
import { usePartyStack } from "../../src/usePartyStack";
import { Icon, useBottomPad } from "../../src/v5/ui";
import { themedSheet } from "../../src/themedStyles";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "../../src/modalOrientations";

function Bar({ r, width = "100%" as any }: { r: BoardRow; width?: any }) {
  const segs = tierSegments(r);
  return (
    <View style={[st.bar, { width }]}>
      {segs.map((s) => <View key={s.k} style={{ flex: s.frac, backgroundColor: TIER_COLORS[s.k], marginRight: 2 }} />)}
    </View>
  );
}

export default function Leaderboard() {
  const p = useLocalSearchParams<{ party: string; tab?: string; how?: string }>();
  const nav = useNavigation();
  const router = useRouter();
  const ins = useSafeAreaInsets();
  const bpad = useBottomPad();
  const { party } = usePartyStack(p.party);
  const [tab, setTab] = useState<"tonight" | "alltime">(p.tab === "alltime" ? "alltime" : "tonight");
  const [board, setBoard] = useState<any>(null);
  const [all, setAll] = useState<any>(null);
  const [how, setHow] = useState(p.how === "1");
  useLayoutEffect(() => {
    nav.setOptions({
      title: "Leaderboard",
      headerRight: () => (
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <AppearanceToggle compact />
          <Pressable onPress={() => setHow(true)} style={{ flexDirection: "row", alignItems: "center", gap: 5, height: 44, flexShrink: 0 }} testID="lb-how" accessibilityRole="button">
            <Icon name="alertc" size={15} color={colors.acc} /><Text style={{ color: colors.acc, fontFamily: font.sb, fontSize: 15 }}>How it works</Text>
          </Pressable>
        </View>
      ),
    });
  }, [nav]);
  useEffect(() => {
    if (!p.party) return;
    const load = () => api(`/api/parties/${p.party}/leaderboard`).then(setBoard).catch(() => {});
    void load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [p.party]);
  useEffect(() => { if (tab === "alltime" && !all) api("/api/leaderboard/alltime").then(setAll).catch(() => {}); }, [tab, all]);
  const rows: BoardRow[] = (tab === "tonight" ? board?.rows : all?.rows) ?? [];
  const hours = tab === "alltime";
  const target = party?.target?.name ?? "Tonight";
  const since = all?.since ? new Date(all.since).toLocaleDateString([], { month: "short", year: "numeric" }) : null;
  const meta = (r: BoardRow) => (hours ? `${Math.round(r.hours ?? r.minutes / 60)} h` : `${Math.round(r.minutes)} min`) + ` · avg ★ ${r.avg_stars?.toFixed(1) ?? "—"}`;
  const open = (r: BoardRow) => (hours ? null : router.push({ pathname: "/party/score", params: { party: p.party, member: r.member } }));

  return (
    <View style={st.screen}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: ins.bottom + 24 }}>
        <View style={st.seg}>
          <Pressable style={[st.segBtn, tab === "tonight" && st.segOn]} onPress={() => setTab("tonight")} testID="lb-tab-tonight"><Text style={[st.segText, tab === "tonight" && { color: colors.ink }]}>{target} · tonight</Text></Pressable>
          <Pressable style={[st.segBtn, tab === "alltime" && st.segOn]} onPress={() => setTab("alltime")} testID="lb-tab-alltime"><Text style={[st.segText, tab === "alltime" && { color: colors.ink }]}>All-time</Text></Pressable>
        </View>
        {hours ? <Text style={st.since}>Members of your parties{since ? ` · since ${since}` : ""}</Text> : null}
        <View style={st.podium} testID="lb-podium">
          {podium(rows).map((r) => {
            const first = r.rank === 1;
            const ring = first ? colors.pri2 : colors.line2;
            return (
              <Pressable key={r.member} style={[st.pod, first && { marginTop: -8 }]} onPress={() => open(r)} testID={`lb-pod-${r.rank}`}>
                <View>
                  <RigAvatar name={r.name} photo={(r.avatar as any)?.photo} size={first ? 84 : 64} ring={ring} ringGap={3} />
                  <View style={[st.rank, first && { backgroundColor: colors.pri2 }]}><Text style={[st.rankText, first && { color: colors.priInk }]}>{r.rank}</Text></View>
                </View>
                <View style={{ flexDirection: "row", alignItems: "center", gap: 5, marginTop: 8 }}>
                  <Text style={st.podName} numberOfLines={1}>{r.name}</Text>
                  {r.is_you ? <Text style={st.you}>YOU</Text> : null}
                </View>
                <Text style={[st.podPts, first && { color: colors.pri, fontSize: 26 }]}>{thousands(r.points)} <Text style={st.ptsUnit}>pts</Text></Text>
                <Text style={st.podMeta} numberOfLines={1}>{meta(r)}</Text>
                <Bar r={r} />
              </Pressable>
            );
          })}
        </View>
        <View style={st.legend}>{["5", "4", "3", "2", "1"].map((k) => <Text key={k} style={st.legendItem}><Text style={{ color: TIER_COLORS[k] }}>■</Text> ★{k}</Text>)}</View>
        <Text style={st.legendNote}>Bars = minutes at each star level · points = minutes × stars</Text>
        <View style={st.card} testID="lb-rows">
          {rows.slice(3).map((r, i, arr) => (
            <Pressable key={r.member} style={[st.row, i < arr.length - 1 && st.sep]} onPress={() => open(r)} testID={`lb-row-${r.rank}`}>
              <Text style={st.rowRank}>{r.rank}</Text>
              <RigAvatar name={r.name} photo={(r.avatar as any)?.photo} size={42} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={st.rowName} numberOfLines={1}>{r.name} <Text style={st.rowMeta}>· {meta(r)}</Text></Text>
                <Text style={st.rowRig} numberOfLines={1}>{[(r.rig ?? (r.avatar as any))?.camera, (r.rig ?? (r.avatar as any))?.telescope].filter(Boolean).join(" · ")}</Text>
                <Bar r={r} />
                <Text style={st.chips}>{tierChips(r, hours).join("  ")}</Text>
              </View>
              <View style={{ alignItems: "flex-end" }}>
                <Text style={st.rowPts}>{thousands(r.points)}</Text>
                <Text style={st.ptsUnit}>pts</Text>
              </View>
            </Pressable>
          ))}
          {!rows.length ? <Text style={[st.rowRig, { padding: 16 }]}>No rated subs yet.</Text> : null}
        </View>
        <Text style={st.foot} testID="lb-foot">{hours ? "Same rule every night: minutes × stars, added up." : board ? boardFoot(board) : ""}</Text>
      </ScrollView>

      <Modal visible={how} transparent animationType="slide" onRequestClose={() => setHow(false)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <Pressable style={st.scrim} onPress={() => setHow(false)} />
        <View style={[st.sheet, { paddingBottom: bpad }]} testID="lb-explainer">
          <View style={st.grab} />
          <ScrollView contentContainerStyle={{ paddingHorizontal: 16 }}>
            <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginTop: 12 }}>
              <Text style={st.h1}>{EXPLAINER.title}</Text>
              <Pressable onPress={() => setHow(false)} hitSlop={10}><Text style={{ color: colors.acc, fontFamily: font.sb, fontSize: 17 }}>Done</Text></Pressable>
            </View>
            <Text style={st.lead}>Every sub gets <Text style={st.b}>1–5 stars</Text> for sharpness. <Text style={st.b}>Points = minutes × stars.</Text> Your score is the total of all your subs.</Text>
            <View style={[st.card, { flexDirection: "row", alignItems: "center", gap: 12, padding: 12, marginTop: 12 }]}>
              <View style={st.exThumb}><Icon name="star" size={18} color={colors.pri2} /></View>
              <Text style={st.exLine}>4 min × <Text style={{ color: colors.pri2 }}>{stars(4)}</Text> = <Text style={{ color: colors.pri }}>16 pts</Text></Text>
            </View>
            <Text style={st.label}>STAR SCALE · STAR SIZE (FWHM)</Text>
            <View style={st.card}>
              <View style={[st.exRow, st.sep]}><Text style={[st.exStars, { opacity: 0 }]}>★★★★★</Text><Text style={st.exHead}>vs tonight's median</Text><Text style={st.exHead}>fallback</Text></View>
              {EXPLAINER.rows.map(([rel, abs], i) => (
                <View key={rel} style={[st.exRow, i < 4 && st.sep]}>
                  <Text style={st.exStars}>{stars(5 - i)}</Text><Text style={st.exVal}>{rel}</Text><Text style={st.exFall}>{abs}</Text>
                </View>
              ))}
            </View>
            {EXPLAINER.notes(board?.median_as ?? null).map((n, i) => (
              <View key={i} style={{ flexDirection: "row", gap: 8, marginTop: 10 }}>
                <Icon name={i === 0 ? "users" : i === 1 ? "target" : i === 2 ? "alertc" : "telescope"} size={14} color={i === 2 ? colors.warn : colors.acc} />
                <Text style={st.note}>{n}</Text>
              </View>
            ))}
          </ScrollView>
        </View>
      </Modal>
    </View>
  );
}

const st = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: colors.bg },
  seg: { flexDirection: "row", borderRadius: 22, borderWidth: 1, borderColor: colors.line2, padding: 3, backgroundColor: colors.glass },
  segBtn: { flex: 1, height: 36, borderRadius: 18, alignItems: "center", justifyContent: "center" },
  segOn: { backgroundColor: colors.surf3 },
  segText: { color: colors.ink2, fontFamily: font.sb, fontSize: 14 },
  since: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5, textAlign: "center", marginTop: 10 },
  podium: { flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", marginTop: 20 },
  pod: { flex: 1, alignItems: "center", paddingHorizontal: 4 },
  rank: { position: "absolute", bottom: -8, alignSelf: "center", left: "50%", marginLeft: -11, width: 22, height: 22, borderRadius: 11, backgroundColor: colors.surf3, borderWidth: 2, borderColor: colors.bg, alignItems: "center", justifyContent: "center" },
  rankText: { color: colors.ink, fontFamily: font.xb, fontSize: 11.5 },
  podName: { color: colors.ink, fontFamily: font.b, fontSize: 15, flexShrink: 1 },
  you: { color: colors.acc, fontFamily: font.b, fontSize: 10, borderWidth: 1, borderColor: "rgba(61,130,115,0.6)", borderRadius: 5, paddingHorizontal: 4, overflow: "hidden" },
  podPts: { color: colors.ink, fontFamily: font.xb, fontSize: 21, marginTop: 1 },
  ptsUnit: { color: colors.ink3, fontFamily: font.sb, fontSize: 12 },
  podMeta: { color: colors.ink3, fontFamily: font.r, fontSize: 11.5, marginBottom: 6 },
  bar: { flexDirection: "row", height: 5, borderRadius: 3, overflow: "hidden", backgroundColor: colors.track, marginTop: 4 },
  legend: { flexDirection: "row", justifyContent: "center", gap: 10, marginTop: 18 },
  legendItem: { color: colors.ink2, fontFamily: font.m, fontSize: 11.5 },
  legendNote: { color: colors.ink3, fontFamily: font.r, fontSize: 12, textAlign: "center", marginTop: 4, marginBottom: 12 },
  card: { borderRadius: 16, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, overflow: "hidden" },
  sep: { borderBottomWidth: 1, borderBottomColor: colors.line },
  row: { flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 12, paddingVertical: 10 },
  rowRank: { color: colors.ink3, fontFamily: font.b, fontSize: 14, width: 16 },
  rowName: { color: colors.ink, fontFamily: font.b, fontSize: 15 },
  rowMeta: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5 },
  rowRig: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5 },
  chips: { color: colors.ink2, fontFamily: font.m, fontSize: 11, marginTop: 4 },
  rowPts: { color: colors.ink, fontFamily: font.xb, fontSize: 19 },
  foot: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5, textAlign: "center", marginTop: 12 },
  scrim: { position: "absolute", left: 0, right: 0, top: 0, bottom: 0, backgroundColor: colors.backdrop },
  sheet: { position: "absolute", left: 0, right: 0, bottom: 0, maxHeight: "90%", backgroundColor: colors.sheet, borderTopLeftRadius: 22, borderTopRightRadius: 22, borderWidth: 1, borderColor: colors.hair, paddingTop: 8 },
  grab: { alignSelf: "center", width: 36, height: 5, borderRadius: 3, backgroundColor: colors.line2 },
  h1: { color: colors.ink, fontFamily: font.xb, fontSize: 22 },
  lead: { color: colors.ink2, fontFamily: font.r, fontSize: 15, lineHeight: 21, marginTop: 8 },
  b: { color: colors.ink, fontFamily: font.b },
  exThumb: { width: 40, height: 40, borderRadius: 9, backgroundColor: colors.surf3, alignItems: "center", justifyContent: "center" },
  exLine: { color: colors.ink, fontFamily: font.b, fontSize: 16 },
  label: { color: colors.ink3, fontFamily: font.b, fontSize: 11.5, letterSpacing: 1.15, marginTop: 18, marginBottom: 8 },
  exRow: { flexDirection: "row", alignItems: "center", paddingHorizontal: 12, minHeight: 40 },
  exStars: { color: colors.pri2, fontSize: 13, width: 96 },
  exHead: { flex: 1, color: colors.ink3, fontFamily: font.r, fontSize: 12.5, textAlign: "right" },
  exVal: { flex: 1, color: colors.ink, fontFamily: font.b, fontSize: 14, textAlign: "right" },
  exFall: { flex: 1, color: colors.ink2, fontFamily: font.m, fontSize: 14, textAlign: "right" },
  note: { color: colors.ink2, fontFamily: font.r, fontSize: 12.5, lineHeight: 17, flex: 1 },
}));
