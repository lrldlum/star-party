import { isDesktopHostShell, isMobile2pParty, MOBILE_2P_CAP_MESSAGE } from "../../src/hosting";
import { StarboardJoin } from "../../src/StarboardJoin";
// Join: open parties you're not in yet (by name), or type a party number from an invite. Opening one shows
// the party with its Join button.
import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { listJoinable, partyTitle, rsvpParty, type PartySummary } from "../../src/parties";
import { api } from "../../src/api";
import { TermsCard } from "../../src/phase2/cards";
import { PhonePartyCard, type PhoneParty } from "../../src/PhonePartyCard";
import { phone, phoneType, PHONE_TAB_PAD } from "../../src/phoneTokens";
import { font } from "../../src/theme";
import { partyNumber } from "../../src/partyName";

function JoinParty() {
  const router = useRouter();
  const [list, setList] = useState<PhoneParty[] | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [chosen, setChosen] = useState<any>(null);
  const [accepted, setAccepted] = useState(false);
  const [role, setRole] = useState<"contributor" | "spectator">("contributor");
  useEffect(() => {
    api("/api/parties/discover?view=discover").then((body) => {
      const parties = ((body.parties || []) as PhoneParty[]).filter((party) => !party.is_member);
      setList(parties);
    }).catch(() => {
      listJoinable().then(setList).catch((e) => { setList([]); setError(e instanceof Error ? e.message : "Could not load parties."); });
    });
  }, []);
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
  async function joinDirect(id: number | string) {
    setError("");
    const listed = (list || []).find((party) => String(party.id) === String(id));
    if (listed && isMobile2pParty(listed) && (listed.member_count || 0) >= 2) {
      setError(MOBILE_2P_CAP_MESSAGE);
      return;
    }
    try {
      const result = await api(`/api/parties/${encodeURIComponent(String(id))}/join`, { method: "POST", body: JSON.stringify({ accept_terms: true, role: "contributor" }) });
      if (result.status === "pending") return setError("Request sent. The host still has to approve you.");
      router.replace({ pathname: "/party/[id]", params: { id: String(id) } });
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not join.";
      if (/already|member|joined/i.test(message)) {
        router.replace({ pathname: "/party/[id]", params: { id: String(id) } });
        return;
      }
      setError(message);
    }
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
    <ScrollView style={[st.screen, { flex: 1, minHeight: 0 }]} contentContainerStyle={{ padding: 20, paddingBottom: PHONE_TAB_PAD }} keyboardShouldPersistTaps="handled">
      <Text style={st.title} accessibilityRole="header">Discover & Join</Text>
      <Text style={st.body}>Find an imaging session or open a party by invitation.</Text>
      {chosen ? (
        <View testID="join-flow" style={st.panel}>
          <Text style={st.cardTitle}>{partyTitle(chosen)}</Text>
          <TermsCard terms={chosen.terms} accepted={accepted} onToggle={() => setAccepted((v) => !v)} />
          <View style={{ flexDirection: "row", gap: 8, marginTop: 8 }}>
            <Pressable style={st.choice} onPress={() => setRole("contributor")}><Text style={st.body}>{role === "contributor" ? "●" : "○"} Contributor</Text></Pressable>
            <Pressable style={st.choice} onPress={() => setRole("spectator")}><Text style={st.body}>{role === "spectator" ? "●" : "○"} Spectator</Text></Pressable>
          </View>
          <Pressable style={[st.go, { marginTop: 10 }]} onPress={requestJoin} testID="request-join"><Text style={st.goText}>{chosen.join_approval ? "Request to join" : "Join"}</Text></Pressable>
        </View>
      ) : null}
      <Text style={st.label}>Party number or invite</Text>
      <View style={{ flexDirection: "row", gap: 8 }}>
        <TextInput style={[st.input, { flex: 1 }]} value={code} onChangeText={setCode} placeholder="e.g. 42 or paste the invite" placeholderTextColor={phone.muted}
          autoCapitalize="none" autoCorrect={false} testID="join-code" />
        <Pressable style={[st.go, !num && { opacity: 0.5 }]} disabled={!num} onPress={() => num && open(num)} testID="join-code-go"><Text style={st.goText}>Open</Text></Pressable>
      </View>
      {(list || [])[0] ? (
        <View style={{ marginTop: 12, marginBottom: 8, padding: 8, borderRadius: 18, backgroundColor: "rgba(98,214,190,0.06)" }}>
          <PhonePartyCard
            party={(list || [])[0] as PartySummary}
            mine={!!(list || [])[0].is_member}
            variant="featured"
            onPrimary={() => joinDirect((list || [])[0].id)}
            onView={() => open((list || [])[0].id)}
            testID={`joinable-${(list || [])[0].id}`}
          />
        </View>
      ) : null}
      <Text style={st.section}>Live Now</Text>
      {list === null ? <Text style={st.body}>Loading…</Text> : null}
      {list && !list.length ? <Text style={st.body}>No other party is open right now.</Text> : null}
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ paddingRight: 20 }}>
      {(list || []).slice(1).map((p) => (
        <PhonePartyCard
          key={p.id}
          party={p as PartySummary}
          mine={!!p.is_member}
          variant="album"
          onPrimary={() => joinDirect(p.id)}
          onView={() => open(p.id)}
          onRsvp={() => {
            void rsvpParty(p.id).then(() => {
              api("/api/parties/discover?view=discover").then((body) => {
                setList(((body.parties || []) as PhoneParty[]).filter((party) => !party.is_member));
              }).catch(() => {});
            }).catch((err) => setError(err instanceof Error ? err.message : "Could not RSVP."));
          }}
          testID={`joinable-${p.id}`}
        />
      ))}
      </ScrollView>
      {error ? <Text style={st.err}>{error}</Text> : null}
    </ScrollView>
  );
}

const st = StyleSheet.create({
  screen: { flex: 1, backgroundColor: phone.canvas },
  title: { color: phone.ink, ...phoneType.heading, fontFamily: font.b, marginBottom: 6 },
  section: { color: phone.ink, ...phoneType.section, fontFamily: font.b, marginTop: 18, marginBottom: 10 },
  body: { color: phone.body, ...phoneType.body, fontFamily: font.r },
  label: { color: phone.body, fontFamily: font.sb, fontSize: 15, marginBottom: 6, marginTop: 14 },
  input: { fontFamily: font.r, backgroundColor: phone.raised, color: phone.ink, borderColor: phone.hair, borderWidth: StyleSheet.hairlineWidth, borderRadius: 12, padding: 14, fontSize: 16, minHeight: 44 },
  go: { minWidth: 72, height: 32, borderRadius: 16, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center", paddingHorizontal: 14 },
  goText: { color: phone.amberInk, fontFamily: font.b, fontSize: 14 },
  panel: { backgroundColor: "rgba(255,255,255,0.04)", borderRadius: 12, padding: 14, marginTop: 12 },
  cardTitle: { color: phone.ink, fontFamily: font.b, fontSize: 18 },
  choice: { minHeight: 44, justifyContent: "center" },
  err: { fontFamily: font.r, color: "#FF8A7A", marginTop: 8, fontSize: 15 },
});

export default function PartyScreen() {
  return isDesktopHostShell() ? <StarboardJoin /> : <JoinParty />;
}
