// Join: open parties you're not in yet (by name), or type a party number from an invite. Opening one shows
// the party with its Join button.
import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { listJoinable, partyTitle, type PartySummary } from "../../src/parties";
import { colors, font } from "../../src/theme";
import { partyNumber } from "../../src/partyName";
import { withV5 } from "../../src/v5/withV5";

function JoinParty() {
  const router = useRouter();
  const [list, setList] = useState<PartySummary[] | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { listJoinable().then(setList).catch((e) => { setList([]); setError(e instanceof Error ? e.message : "Could not load parties."); }); }, []);
  const open = (id: number | string) => router.replace({ pathname: "/party/[id]", params: { id: String(id) } });
  const num = partyNumber(code);
  return (
    <ScrollView style={st.screen} contentContainerStyle={{ padding: 16, paddingBottom: 60 }} keyboardShouldPersistTaps="handled">
      <Text style={st.kicker}>JOIN PARTY</Text>
      <Text style={st.title}>Join a party</Text>
      <Text style={st.label}>Party number or invite</Text>
      <View style={{ flexDirection: "row", gap: 8 }}>
        <TextInput style={[st.input, { flex: 1 }]} value={code} onChangeText={setCode} placeholder="e.g. 42 or paste the invite" placeholderTextColor={colors.muted}
          autoCapitalize="none" autoCorrect={false} testID="join-code" />
        <Pressable style={[st.go, !num && { opacity: 0.5 }]} disabled={!num} onPress={() => num && open(num)} testID="join-code-go"><Text style={st.goText}>Open</Text></Pressable>
      </View>
      <Text style={[st.label, { marginTop: 18 }]}>Open parties</Text>
      {list === null ? <Text style={st.muted}>Loading…</Text> : null}
      {list && !list.length ? <Text style={st.muted}>No other party is open right now.</Text> : null}
      {(list || []).map((p) => (
        <Pressable key={p.id} style={st.card} onPress={() => open(p.id)} testID={`joinable-${p.id}`} accessibilityRole="button">
          <Text style={st.cardTitle}>{partyTitle(p)}</Text>
          <Text style={st.muted}>{p.target?.name ? `${p.target.name} · ` : ""}Host {p.host?.display_name ?? "?"} · {p.member_count ?? 1} in{p.members?.length ? ` (${p.members.slice(0, 4).map((m) => m.display_name).join(", ")}${p.members.length > 4 ? "…" : ""})` : ""} · party {p.id}</Text>
        </Pressable>
      ))}
      {error ? <Text style={st.err}>{error}</Text> : null}
    </ScrollView>
  );
}

const st = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "transparent" },
  kicker: { color: colors.amber, letterSpacing: 1.4, fontSize: 12, fontFamily: font.xb },
  title: { color: colors.ink, fontSize: 30, fontFamily: font.xb, marginBottom: 14 },
  label: { color: colors.muted, fontFamily: font.sb, marginBottom: 6 },
  input: { fontFamily: font.r, backgroundColor: colors.glass2, color: colors.ink, borderColor: colors.line, borderWidth: 1.5, borderRadius: 16, padding: 14, fontSize: 16 },
  go: { minWidth: 80, borderRadius: 14, backgroundColor: colors.amber, alignItems: "center", justifyContent: "center" },
  goText: { color: colors.amberInk, fontFamily: font.xb },
  card: { backgroundColor: colors.glass2, borderRadius: 16, padding: 14, marginTop: 10, borderWidth: 1, borderColor: colors.line },
  cardTitle: { color: colors.ink, fontFamily: font.b, fontSize: 17 },
  muted: { fontFamily: font.r, color: colors.muted, marginTop: 2 },
  err: { fontFamily: font.r, color: colors.rose, marginTop: 8 },
});

export default withV5(JoinParty, { art: "app" });
