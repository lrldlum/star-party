// Screen 18 (SPEC §3.2): compare any two masters (the group or any member) with a slider on the image and the
// table: Subs · minutes, Calibration, Star size (FWHM), Corner falloff, Noise (relative to the group).
import { useLocalSearchParams, useNavigation } from "expo-router";
import { useEffect, useLayoutEffect, useState } from "react";
import { Modal, Pressable, ScrollView, Text, useWindowDimensions, View } from "react-native";
import { api } from "../../src/api";
import { CompareSlider } from "../../src/CompareSlider";
import { calibrationWord, compareRows, groupCalibrationWord, memberChannel, type GroupInfo, type MemberRow } from "../../src/partyFeatures";
import { RigAvatar } from "../../src/RigAvatar";
import { colors, font } from "../../src/theme";
import { usePartyStack } from "../../src/usePartyStack";
import { Icon } from "../../src/v5/ui";
import { themedSheet } from "../../src/themedStyles";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "../../src/modalOrientations";

export default function CompareMasters() {
  const p = useLocalSearchParams<{ party: string; a?: string; b?: string }>();
  const nav = useNavigation();
  const win = useWindowDimensions();
  const { stackId, server, headers, byId } = usePartyStack(p.party);
  const [data, setData] = useState<{ group: GroupInfo; members: MemberRow[] } | null>(null);
  const [a, setA] = useState(p.a || "group");
  const [b, setB] = useState(p.b || "group");
  const [pick, setPick] = useState<null | "a" | "b">(null);
  useLayoutEffect(() => { nav.setOptions({ title: "Compare masters" }); }, [nav]);
  useEffect(() => { if (stackId) api(`/api/stacks/${stackId}/masters/members`).then(setData).catch(() => {}); }, [stackId]);
  const members = data?.members ?? [];
  const side = (id: string) => {
    if (id === "group" || !members.find((m) => m.member === id)) {
      const g = data?.group;
      return { id: "group", name: "Group", subs: g?.subs ?? 0, minutes: g?.minutes ?? 0, calibration: groupCalibrationWord(members), metrics: g,
        uri: stackId ? `${server}/api/stacks/${stackId}/masters/color/preview` : null };
    }
    const m = members.find((x) => x.member === id)!;
    const ch = memberChannel(m);
    return { id, name: m.name, subs: m.subs, minutes: m.minutes, calibration: calibrationWord(m.calibration), metrics: ch?.metrics,
      uri: stackId ? `${server}/api/stacks/${stackId}/masters/member/${id}/${ch?.channel ?? "color"}/preview` : null };
  };
  const A = side(a), B = side(b);
  const rows = compareRows(A, B, data?.group?.noise ?? null);
  const w = win.width - 32;
  const icon = (s: { id: string; name: string }) => (s.id === "group" ? <Icon name="layers" size={13} color={colors.pri} /> : <RigAvatar name={s.name} photo={byId[s.id]?.rig?.photo} size={18} />);
  return (
    <View style={st.screen}>
      <ScrollView contentContainerStyle={{ padding: 16 }}>
        <View style={{ borderRadius: 18, overflow: "hidden", borderWidth: 1, borderColor: colors.hair }}>
          <CompareSlider left={A.uri} right={B.uri} headers={headers} width={w} height={Math.round(w * 0.82)}
            leftLabel={A.name} rightLabel={<Text style={B.id === "group" ? { color: colors.pri } : undefined}>{B.name}</Text>} leftIcon={icon(A)} rightIcon={icon(B)} />
        </View>
        <View style={{ flexDirection: "row", gap: 10, marginTop: 12 }}>
          {([["a", A], ["b", B]] as const).map(([k, s]) => (
            <Pressable key={k} style={st.pickBtn} onPress={() => setPick(k)} testID={`compare-pick-${k}`}>
              {icon(s)}<Text style={st.pickText} numberOfLines={1}>{s.name}</Text><Icon name="chev" size={14} color={colors.ink3} />
            </Pressable>
          ))}
        </View>
        <View style={st.table} testID="compare-table">
          <View style={st.tr}><Text style={st.tk} /><Text style={st.th}>{A.name.toUpperCase()}</Text><Text style={st.th}>{B.name.toUpperCase()}</Text></View>
          {rows.map((r) => (
            <View key={r.k} style={st.tr}>
              <Text style={st.tk}>{r.k}</Text>
              <Text style={[st.tv, r.aWarn && { color: colors.warn }]}>{r.a}</Text>
              <Text style={[st.tv, r.bWarn && { color: colors.warn }]}>{r.b}</Text>
            </View>
          ))}
        </View>
        <Text style={st.foot}>Drag the slider on the image. Pick any two: Group or any member.</Text>
      </ScrollView>
      <Modal visible={!!pick} transparent animationType="fade" onRequestClose={() => setPick(null)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <Pressable style={st.scrim} onPress={() => setPick(null)}>
          <View style={st.menu}>
            {[{ member: "group", name: "Group" } as any, ...members].map((m) => (
              <Pressable key={m.member} style={st.menuRow} onPress={() => { pick === "a" ? setA(m.member) : setB(m.member); setPick(null); }}>
                {icon({ id: m.member, name: m.name })}<Text style={st.pickText}>{m.name}</Text>
              </Pressable>
            ))}
          </View>
        </Pressable>
      </Modal>
    </View>
  );
}

const st = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: colors.bg },
  pickBtn: { flex: 1, height: 46, borderRadius: 14, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 12 },
  pickText: { color: colors.ink, fontFamily: font.b, fontSize: 15, flex: 1 },
  table: { marginTop: 12, borderRadius: 16, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, overflow: "hidden" },
  tr: { flexDirection: "row", alignItems: "center", minHeight: 42, paddingHorizontal: 12, borderBottomWidth: 1, borderBottomColor: colors.line },
  th: { width: 86, textAlign: "right", color: colors.ink3, fontFamily: font.b, fontSize: 11.5, letterSpacing: 1 },
  tk: { flex: 1, color: colors.ink2, fontFamily: font.r, fontSize: 14 },
  tv: { width: 86, textAlign: "right", color: colors.ink, fontFamily: font.b, fontSize: 14 },
  foot: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5, marginTop: 10 },
  scrim: { flex: 1, backgroundColor: colors.backdrop, justifyContent: "center", padding: 32 },
  menu: { borderRadius: 16, backgroundColor: colors.sheet, borderWidth: 1, borderColor: colors.line2, overflow: "hidden" },
  menuRow: { flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 14, height: 48, borderBottomWidth: 1, borderBottomColor: colors.line },
}));
