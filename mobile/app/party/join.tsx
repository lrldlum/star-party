import { isDesktopHostShell } from "../../src/hosting";
import { StarboardJoin } from "../../src/StarboardJoin";
// Join: open parties you're not in yet (by name), or type a party number from an invite. Opening one shows
// the party with its Join button.
import { Image as ExpoImage } from "expo-image";
import { useFocusEffect, useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { listJoinable, partyTitle, type PartySummary } from "../../src/parties";
import { api } from "../../src/api";
import { TermsCard } from "../../src/phase2/cards";
import { colors, font } from "../../src/theme";
import { PARTY_CARD_POLL_MS, usePartyThumbnail } from "../../src/partyThumbnail";
import { partyNumber } from "../../src/partyName";
import { withV5 } from "../../src/v5/withV5";

function JoinThumbnail({ path }: { path?: string | null }) {
  const photo = usePartyThumbnail(path);
  const [failed, setFailed] = useState<string>();
  return photo && photo.uri !== failed ? <ExpoImage source={photo} contentFit="cover" cachePolicy="none"
    style={st.thumbnail} testID="live-stack-thumbnail" onError={() => setFailed(photo.uri)} /> : null;
}

function JoinParty() {
  const router = useRouter();
  const [list, setList] = useState<PartySummary[] | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [chosen, setChosen] = useState<any>(null);
  const [accepted, setAccepted] = useState(false);
  const [role, setRole] = useState<"contributor" | "spectator">("contributor");
  useFocusEffect(useCallback(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const parties = await listJoinable();
        if (active) setList(parties);
      } catch (e) {
        if (active) {
          setList([]);
          setError(e instanceof Error ? e.message : "Could not load parties.");
        }
      }
      if (active) timer = setTimeout(load, PARTY_CARD_POLL_MS);
    }
    void load();
    return () => { active = false; clearTimeout(timer); };
  }, []));
  async function open(id: number | string) {
    setError("");
    try {
      const body = await api(`/api/parties/${encodeURIComponent(String(id))}`);
      const party = body.party || body;
      if (party.terms?.must_accept || party.visibility === "invite" || party.join_approval) {
        setChosen(party);
        setAccepted(false);
        return;
      }
    } catch { /* still open the room */ }
    router.replace({ pathname: "/party/[id]", params: { id: String(id) } });
  }
  async function requestJoin() {
    if (!chosen) return;
    if (chosen.terms?.must_accept && !accepted) return setError("Accept the party terms to join.");
    try {
      const result = await api(`/api/parties/${chosen.id}/join`, { method: "POST", body: JSON.stringify({ accept_terms: accepted || !chosen.terms?.must_accept, role }) });
      if (result.status === "pending") return setError("Request sent. The host still has to approve you.");
      router.replace({ pathname: "/party/[id]", params: { id: String(chosen.id) } });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not join.");
    }
  }
  const num = partyNumber(code);
  return (
    <ScrollView style={st.screen} contentContainerStyle={{ padding: 16, paddingBottom: 60 }} keyboardShouldPersistTaps="handled">
      <Text style={st.kicker}>JOIN PARTY</Text>
      <Text style={st.title}>Join a party</Text>
      {chosen ? (
        <View testID="join-flow">
          <Text style={st.cardTitle}>{partyTitle(chosen)}</Text>
          <TermsCard terms={chosen.terms} accepted={accepted} onToggle={() => setAccepted((v) => !v)} />
          <View style={{ flexDirection: "row", gap: 8, marginTop: 8 }}>
            <Pressable onPress={() => setRole("contributor")}><Text style={st.muted}>{role === "contributor" ? "●" : "○"} Contributor</Text></Pressable>
            <Pressable onPress={() => setRole("spectator")}><Text style={st.muted}>{role === "spectator" ? "●" : "○"} Spectator</Text></Pressable>
          </View>
          <Pressable style={[st.go, { marginTop: 10 }]} onPress={requestJoin} testID="request-join"><Text style={st.goText}>{chosen.join_approval ? "Request to join" : "Join"}</Text></Pressable>
        </View>
      ) : null}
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
          <JoinThumbnail path={p.thumbnail_url} />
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
  thumbnail: { height: 110, borderRadius: 10, marginBottom: 10 },
  cardTitle: { color: colors.ink, fontFamily: font.b, fontSize: 17 },
  muted: { fontFamily: font.r, color: colors.muted, marginTop: 2 },
  err: { fontFamily: font.r, color: colors.rose, marginTop: 8 },
});

const LegacyScreen = withV5(JoinParty, { art: "app" });

export default function PartyScreen() {
  return isDesktopHostShell() ? <StarboardJoin /> : <LegacyScreen />;
}
