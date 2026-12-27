import { isDesktopHostShell, isMobile2pParty, MOBILE_2P_CAP_MESSAGE } from "../../src/hosting";
import { StarboardJoin } from "../../src/StarboardJoin";
// Join: open parties you're not in yet (by name), or type a party number from an invite. Opening one shows
// the party with its Join button.
import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View, useWindowDimensions } from "react-native";
import { listJoinable, partyTitle, rsvpParty, type PartySummary } from "../../src/parties";
import { api } from "../../src/api";
import { TermsCard } from "../../src/phase2/cards";
import { PhoneBrowseHero, PhonePartyCard, type PhoneParty } from "../../src/PhonePartyCard";
import { groupBrowseParties } from "../../src/browseParties";
import { phone, phoneType, PHONE_TAB_PAD } from "../../src/phoneTokens";
import { useNightMode } from "../../src/NightMode";
import { useAppearance } from "../../src/Appearance";
import { font } from "../../src/theme";
import { partyNumber } from "../../src/partyName";
import { themedSheet } from "../../src/themedStyles";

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
      if (/sign in|401|unauthor/i.test(message)) {
        router.push("/login");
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
  const { night } = useNightMode();
  const { resolved } = useAppearance();
  const { width } = useWindowDimensions();
  const cols = width >= 1200 ? 5 : width >= 980 ? 4 : width >= 720 ? 3 : 2;
  const grouped = groupBrowseParties(list || []);
  const light = !night && resolved === "light";
  const canvas = night ? "#000000" : light ? phone.canvas : "#101216";
  const ink = night ? "#FF0000" : light ? phone.ink : "#FFFFFF";
  const muted = night ? "rgba(255,0,0,.72)" : light ? phone.muted : "rgba(255,255,255,.55)";
  return (
    <ScrollView style={[st.screen, { flex: 1, minHeight: 0, backgroundColor: canvas }]} contentContainerStyle={{ padding: 16, paddingBottom: PHONE_TAB_PAD }} keyboardShouldPersistTaps="handled">
      <PhoneBrowseHero
        parties={list || []}
        fallbackTitle="Available Star Parties"
        fallbackSubtitle="Find an imaging session or open a party by invitation."
        onJoin={(party) => joinDirect(party.id)}
        onView={(party) => open(party.id)}
      />
      {error ? <Text style={st.err}>{error}</Text> : null}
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
      <Text style={[st.label, { color: muted }]}>Party number or invite</Text>
      <View style={{ flexDirection: "row", gap: 8 }}>
        <TextInput style={[st.input, { flex: 1, color: ink, backgroundColor: light ? phone.grouped : "rgba(255,255,255,.08)" }]} value={code} onChangeText={setCode} placeholder="e.g. 42 or paste the invite" placeholderTextColor={phone.muted}
          autoCapitalize="none" autoCorrect={false} testID="join-code" />
        <Pressable style={[st.go, !num && { opacity: 0.5 }]} disabled={!num} onPress={() => num && open(num)} testID="join-code-go"><Text style={st.goText}>Open</Text></Pressable>
      </View>
      {list === null ? <Text style={[st.body, { color: muted }]}>Loading…</Text> : null}
      {list && !list.length ? <Text style={[st.body, { color: muted }]}>No other party is open right now.</Text> : null}
      {grouped.live.length ? <Text style={[st.section, { color: ink }]}>Live Now</Text> : null}
      <View style={st.grid}>
      {grouped.live.map((p) => (
        <View key={p.id} style={[st.gridItem, { width: `${100 / cols}%` }]}>
        <PhonePartyCard
          party={p as PartySummary}
          mine={!!p.is_member}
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
        </View>
      ))}
      </View>
      {grouped.scheduled.length ? <Text style={[st.section, { color: ink }]}>Starting Tonight</Text> : null}
      <View style={st.grid}>
      {grouped.scheduled.map((p) => (
        <View key={p.id} style={[st.gridItem, { width: `${100 / cols}%` }]}>
        <PhonePartyCard
          party={p as PartySummary}
          mine={!!p.is_member}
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
        </View>
      ))}
      </View>
    </ScrollView>
  );
}

const st = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: phone.canvas },
  title: { color: phone.ink, ...phoneType.heading, fontFamily: font.b, marginBottom: 6, letterSpacing: -0.67 },
  section: { color: phone.ink, ...phoneType.section, fontFamily: font.b, marginTop: 18, marginBottom: 10, letterSpacing: -0.22 },
  grid: { flexDirection: "row", flexWrap: "wrap", marginHorizontal: -6 },
  gridItem: { width: "50%", paddingHorizontal: 6, marginBottom: 12, flexGrow: 0 },
  body: { color: phone.body, ...phoneType.body, fontFamily: font.r },
  label: { color: phone.muted, fontFamily: font.sb, fontSize: 13, marginBottom: 6, marginTop: 14 },
  input: { fontFamily: font.r, backgroundColor: phone.surface, color: phone.ink, borderWidth: 0, borderRadius: 8, paddingHorizontal: 10, fontSize: 13, minHeight: 28, height: 28 },
  go: { minWidth: 64, minHeight: 28, height: 28, borderRadius: 14, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center", paddingHorizontal: 13 },
  goText: { color: phone.amberInk, fontFamily: font.b, fontSize: 12 },
  panel: { backgroundColor: "transparent", borderRadius: 0, padding: 0, marginTop: 12, borderTopWidth: 1, borderTopColor: phone.hair, paddingTop: 10 },
  cardTitle: { color: phone.ink, fontFamily: font.b, fontSize: 18 },
  choice: { minHeight: 44, justifyContent: "center" },
  err: { fontFamily: font.r, color: phone.live, marginTop: 8, fontSize: 15 },
}));

export default function PartyScreen() {
  return isDesktopHostShell() ? <StarboardJoin /> : <JoinParty />;
}
