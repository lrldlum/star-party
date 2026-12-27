// Party settings. Opens from the party switcher (the party list), not a sidebar item.
import { Stack, useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Platform, Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { useFocusEffect } from "expo-router";
import { api } from "../../src/api";
import { RigCompare } from "../../src/RigCompare";
import { JoinRequestFacts } from "../../src/JoinRequestFacts";
import { TermsCard } from "../../src/phase2/cards";
import { PartyLifecycle } from "../../src/PartyLifecycle";
import { partyAfterLifecycle } from "../../src/partyUtils";
import { colors, font } from "../../src/theme";
import { withV5 } from "../../src/v5/withV5";
import { isDesktopHostShell } from "../../src/hosting";
import { SessionScheduleFields } from "../../src/SessionScheduleFields";
import { formatStartsAt, fromLocalInput, scheduleError, sessionStartIso, toLocalInput } from "../../src/partySchedule";
import { themedSheet } from "../../src/themedStyles";

const VIS = [
  ["public", "Public", "Listed in search. Anyone can ask to join."],
  ["unlisted", "Unlisted", "Hidden from search and listings. Open it with the code."],
  ["invite", "Invite-only", "The host approves every joiner."],
] as const;

function PartySettings() {
  const { id } = useLocalSearchParams<{ id?: string }>();
  const router = useRouter();
  const [party, setParty] = useState<any>(null);
  const [error, setError] = useState("");
  const [resolvedId, setResolvedId] = useState(() => (id && /^\d+$/.test(String(id)) ? String(id) : ""));
  const [menu, setMenu] = useState<number | null>(null);
  const [voting, setVoting] = useState("");
  const [acquisition, setAcquisition] = useState("");
  const [exp, setExp] = useState("");
  const [startLocal, setStartLocal] = useState("");
  const [endLocal, setEndLocal] = useState("");
  const load = useCallback(async () => {
    let partyId = id && /^\d+$/.test(String(id)) ? String(id) : resolvedId;
    if (!partyId) {
      try {
        const cur = await api("/api/parties/current");
        partyId = String(cur?.party?.id ?? cur?.id ?? "");
      } catch { partyId = ""; }
      if (!/^\d+$/.test(partyId)) {
        setError("Open a Star Party to change its settings.");
        return;
      }
      setResolvedId(partyId);
    }
    try {
      const body = await api(`/api/parties/${encodeURIComponent(partyId)}`);
      const next = body.party || body;
      setParty(next);
      setVoting(next.terms?.voting_policy || "");
      setAcquisition(next.terms?.acquisition_policy || "");
      setExp(next.terms?.export_policy || "");
      setStartLocal(toLocalInput(sessionStartIso(next)));
      setEndLocal(toLocalInput(next.session_ends_at || next.session?.ends_at));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load settings.");
    }
  }, [id, resolvedId]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  async function save(patch: Record<string, unknown>) {
    setError("");
    try {
      const next = await api(`/api/parties/${party.id}/access`, { method: "PATCH", body: JSON.stringify(patch) });
      setParty(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    }
  }

  async function review(userId: number, decision: "approve" | "deny") {
    await api(`/api/parties/${party.id}/members/${userId}/review`, { method: "POST", body: JSON.stringify({ decision }) });
    load();
  }

  if (!party) {
    return <View style={styles.screen}><Text style={styles.title}>Party settings</Text><Text style={styles.muted}>{error || "Loading…"}</Text></View>;
  }
  const access = party.access || {};
  const cap = access.capacity || {};
  const desktop = isDesktopHostShell() || Platform.OS === "web";
  async function saveSchedule() {
    const when = scheduleError(startLocal, endLocal);
    if (when) { setError(when); return; }
    await save({ session_starts_at: fromLocalInput(startLocal), session_ends_at: fromLocalInput(endLocal) });
  }
  return (
    <ScrollView style={styles.screen} contentContainerStyle={{ padding: 16, paddingBottom: 40 }} testID="party-settings">
      <Stack.Screen options={{ title: "Party settings" }} />
      <Text style={styles.kicker}>PARTY SETTINGS</Text>
      <Text style={styles.title}>{party.name || "Party settings"}</Text>
      <Text style={styles.muted}>Code {access.code || `P${party.id}`} · {cap.rigs_used ?? party.imaging_rigs ?? 1} of {cap.rigs ?? party.max_rigs ?? 12} rigs · ASIAIR read-only</Text>
      {formatStartsAt(sessionStartIso(party)) ? <Text style={styles.muted} testID="settings-starts">{formatStartsAt(sessionStartIso(party))}</Text> : null}
      <Text style={styles.muted} testID="settings-rsvp-count">{party.rsvp_count ?? 0} RSVP{(party.rsvp_count ?? 0) === 1 ? "" : "s"}</Text>
      {party.is_host ? (
        <View>
          <Text style={styles.label}>Club night</Text>
          <SessionScheduleFields web={desktop} start={startLocal} end={endLocal} onStart={setStartLocal} onEnd={setEndLocal} />
          <Pressable style={styles.btn} onPress={() => void saveSchedule()} testID="save-schedule">
            <Text style={styles.btnText}>Save schedule</Text>
          </Pressable>
        </View>
      ) : null}
      <Text style={styles.label}>Visibility</Text>
      <View style={{ gap: 8 }}>
        {VIS.map(([key, title, copy]) => (
          <Pressable key={key} onPress={() => save({ visibility: key })} testID={`visibility-${key}`}
            style={[styles.opt, party.visibility === key && styles.on]}>
            <Text style={styles.optTitle}>{title}</Text>
            <Text style={styles.muted}>{copy}</Text>
          </Pressable>
        ))}
      </View>
      <TermsCard terms={{ ...party.terms, voting_policy: voting, acquisition_policy: acquisition, export_policy: exp }} />
      {party.is_host ? (
        <View>
          <Text style={styles.label}>Voting policy</Text>
          <TextInput style={styles.input} value={voting} onChangeText={setVoting} placeholder="One vote each" placeholderTextColor={colors.ink3} />
          <Text style={styles.label}>Acquisition policy</Text>
          <TextInput style={styles.input} value={acquisition} onChangeText={setAcquisition} placeholder="How frames are taken" placeholderTextColor={colors.ink3} />
          <Text style={styles.label}>Export / data-use policy</Text>
          <TextInput style={styles.input} value={exp} onChangeText={setExp} placeholder="Who may share the stack" placeholderTextColor={colors.ink3} />
          <Pressable style={styles.btn} onPress={() => save({ voting_policy: voting, acquisition_policy: acquisition, export_policy: exp })} testID="save-terms">
            <Text style={styles.btnText}>Save terms</Text>
          </Pressable>
        </View>
      ) : null}
      <Text style={styles.label}>Waiting to join</Text>
      {(access.join_requests || []).length === 0 ? <Text style={styles.muted}>No one is waiting.</Text> : null}
      {(access.join_requests || []).map((person: any) => (
        <View key={person.user_id} style={styles.opt} testID="join-request">
          <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
            <Text style={styles.optTitle}>{person.display_name} · {person.role}</Text>
            {party.is_host || party.rights?.approve ? (
              <Pressable onPress={() => setMenu(menu === person.user_id ? null : person.user_id)} accessibilityLabel="Rig comparison" testID="join-request-menu"
                style={styles.dots}><Text style={styles.dotsText}>…</Text></Pressable>
            ) : null}
          </View>
          {person.rating !== undefined || person.calibration !== undefined ? <JoinRequestFacts person={person} /> : null}
          {menu === person.user_id ? <RigCompare partyId={party.id} userId={person.user_id} name={person.display_name} /> : null}
          {party.is_host || party.rights?.approve ? (
            <View style={{ flexDirection: "row", gap: 8, marginTop: 8 }}>
              <Pressable onPress={() => review(person.user_id, "deny")}><Text style={styles.muted}>Deny</Text></Pressable>
              <Pressable onPress={() => review(person.user_id, "approve")} testID="approve-request"><Text style={styles.link}>Approve</Text></Pressable>
            </View>
          ) : null}
        </View>
      ))}
      <PartyLifecycle party={party} onChanged={(next) => {
        setParty((current: any) => partyAfterLifecycle(current, next) || current);
        void load();
      }} />
      {error ? <Text style={styles.err}>{error}</Text> : null}
      <Pressable onPress={() => router.back()} style={{ marginTop: 16 }}><Text style={styles.link}>Back</Text></Pressable>
    </ScrollView>
  );
}

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: "transparent" },
  kicker: { color: colors.pri, fontFamily: font.b, fontSize: 11, letterSpacing: 1 },
  title: { color: colors.ink, fontFamily: font.b, fontSize: 28, marginTop: 4 },
  label: { color: colors.ink3, fontFamily: font.b, fontSize: 12, marginTop: 14, marginBottom: 6, letterSpacing: 0.6 },
  muted: { color: colors.ink3, fontFamily: font.r, fontSize: 13 },
  opt: { borderWidth: 1, borderColor: colors.line, borderRadius: 14, padding: 12, backgroundColor: colors.glass2 },
  on: { borderColor: colors.pri },
  optTitle: { color: colors.ink, fontFamily: font.b, fontSize: 16 },
  input: { backgroundColor: colors.field, color: colors.ink, borderColor: colors.fieldLine, borderWidth: 1, borderRadius: 14, padding: 12, fontFamily: font.r },
  btn: { marginTop: 12, backgroundColor: colors.pri, borderRadius: 24, minHeight: 48, alignItems: "center", justifyContent: "center" },
  btnText: { color: colors.priInk, fontFamily: font.b },
  dots: { minWidth: 36, minHeight: 28, alignItems: "center", justifyContent: "center", borderRadius: 14, borderWidth: 1, borderColor: colors.line2 },
  dotsText: { color: colors.ink, fontFamily: font.b, fontSize: 18, lineHeight: 20 },
  link: { color: colors.acc, fontFamily: font.b },
  err: { color: colors.err, marginTop: 8, fontFamily: font.r },
}));

export default withV5(PartySettings, { art: "app" });