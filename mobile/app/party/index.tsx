// Star Party home: my ACTIVE parties (ended ones and their stacks are in the Library), and Create party on any
// target with an optional name (prefilled "<target> · <date>"). Join finds other open parties.
// Create: search Messier / NGC / IC / names, take the target read from your ASIAIR, or type RA / Dec.
// Voting is optional ("Let everyone vote instead").
import { Link, useFocusEffect, useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { useAsiair } from "../../src/asiair/rn/controller";
import { createParty, listJoinable, listMyParties, partyTitle, suggestTarget, type PartySummary, type TargetCard, type TargetPick } from "../../src/parties";
import { cleanName, defaultPartyName, NAME_MAX } from "../../src/partyName";
import { TargetSearch } from "../../src/TargetSearch";
import { colors } from "../../src/theme";

export default function PartyList() {
  const router = useRouter();
  const s = useAsiair();
  const [parties, setParties] = useState<PartySummary[] | null>(null);
  const [openParties, setOpenParties] = useState<PartySummary[]>([]);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [suggestion, setSuggestion] = useState<TargetCard | null>(null);
  const [picked, setPicked] = useState<{ t: TargetPick; label: string } | null>(null);
  const [name, setName] = useState("");
  const [nameTouched, setNameTouched] = useState(false);

  const load = useCallback(async () => {
    try {
      const [mine, joinable] = await Promise.all([
        listMyParties(),
        listJoinable().catch(() => [] as PartySummary[]),
      ]);
      setParties(mine);
      setOpenParties(joinable);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load parties.");
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  async function openCreate() {
    setCreating(true);
    setPicked(null);
    setName("");
    setNameTouched(false);
    if (s.groups.length) suggestTarget(s.groups).then(setSuggestion).catch(() => {});
  }

  function open(p: PartySummary) {
    router.push(p.status === "voting" ? { pathname: "/party/vote", params: { id: String(p.id) } } : { pathname: "/party/[id]", params: { id: String(p.id) } });
  }

  async function create(target: { name?: string; ra?: number; dec?: number } | null, voting = false) {
    setBusy(true);
    setError("");
    try {
      const p = await createParty(target, voting, voting ? undefined : cleanName(name) || undefined);
      setCreating(false);
      open(p);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the party.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <ScrollView style={styles.screen} contentContainerStyle={{ paddingBottom: 140 }} keyboardShouldPersistTaps="handled">
      <Text style={styles.title}>Star Parties</Text>
      <Text style={styles.muted}>Your active parties. Ended ones and their stacks are in the Library.</Text>
      {creating ? (
        <View style={styles.panel} testID="create-panel">
          <Text style={styles.h}>New party · pick the target</Text>
          {picked ? (
            <>
              <Text style={styles.muted} testID="picked-target">Target: {picked.label} · <Text style={styles.link} onPress={() => setPicked(null)}>change</Text></Text>
              <Text style={[styles.muted, { marginTop: 8 }]}>Party name (optional)</Text>
              <TextInput style={styles.input} value={name} maxLength={NAME_MAX} testID="party-name-input" accessibilityLabel="Party name"
                onChangeText={(v) => { setNameTouched(true); setName(v); }} placeholder="Give your party a name" placeholderTextColor={colors.muted} />
              <Pressable style={styles.button} onPress={() => create(picked.t)} disabled={busy} testID="create-submit"><Text style={styles.buttonText}>{busy ? "Starting…" : "Start party"}</Text></Pressable>
            </>
          ) : (
            <TargetSearch suggestion={suggestion} busy={busy} cta="Use this target"
              onPick={(t, label) => { setPicked({ t, label }); if (!nameTouched) setName(defaultPartyName(label)); }} />
          )}
          <Pressable onPress={() => create(null, true)} disabled={busy} testID="create-vote"><Text style={styles.link}>Let everyone vote on the target instead</Text></Pressable>
          <Pressable onPress={() => setCreating(false)}><Text style={styles.link}>Cancel</Text></Pressable>
        </View>
      ) : (
        <>
          <Pressable style={styles.button} onPress={openCreate} testID="create-party"><Text style={styles.buttonText}>Create party</Text></Pressable>
          <View style={styles.row}>
            <Pressable style={styles.ghost} onPress={() => router.push("/party/join")} testID="join-party" accessibilityRole="button"><Text style={styles.ghostText}>Join a party</Text></Pressable>
            <Pressable style={styles.ghost} onPress={() => router.push("/library")} testID="open-library" accessibilityRole="button"
              accessibilityLabel="Library: saved masters and finished stacks"><Text style={styles.ghostText}>Library</Text></Pressable>
          </View>
        </>
      )}
      {error ? <Text style={styles.error}>{error}</Text> : null}
      {parties === null && !error ? <Text style={styles.muted}>Loading parties…</Text> : null}
      {parties && !parties.length && !openParties.length ? <Text style={styles.muted} testID="parties-empty">No active parties. Create one, or join one.</Text> : null}
      {(parties || []).map((p) => {
        const vis = p.target?.visibility;
        const names = p.members?.length ? ` (${p.members.slice(0, 4).map((m) => m.display_name).join(", ")}${p.members.length > 4 ? "…" : ""})` : "";
        return (
          <Pressable key={p.id} style={[styles.card, p.is_member && styles.mine]} onPress={() => open(p)} testID={`party-${p.id}`} accessibilityRole="button">
            <Text style={styles.kicker}>{p.status === "voting" ? "VOTING" : "LIVE"}{p.is_member ? " · YOU'RE IN" : ""}</Text>
            <Text style={styles.cardTitle} testID={`party-name-${p.id}`}>{partyTitle(p)}</Text>
            {p.name && p.target?.name ? <Text style={styles.muted}>{p.target.name}</Text> : null}
            <Text style={styles.muted}>
              Host {p.host?.display_name ?? "?"} · {p.member_count ?? 1} {(p.member_count ?? 1) === 1 ? "member" : "members"}{names}
              {p.stack?.accepted_count ? ` · ${p.stack.accepted_count} subs` : ""}
            </Text>
            {vis ? <Text style={styles.muted}>{vis.altitude}° up now · {vis.hours_above_30} h above 30° tonight</Text> : null}
          </Pressable>
        );
      })}
      {openParties.length ? (
        <View style={{ marginTop: 20 }} testID="open-parties-section">
          <Text style={styles.h}>Open live parties</Text>
          {openParties.map((p) => {
            const vis = p.target?.visibility;
            const names = p.members?.length ? ` (${p.members.slice(0, 4).map((m) => m.display_name).join(", ")}${p.members.length > 4 ? "…" : ""})` : "";
            return (
              <Pressable key={p.id} style={styles.card} onPress={() => open(p)} testID={`open-party-${p.id}`} accessibilityRole="button">
                <Text style={styles.kicker}>{p.status === "voting" ? "VOTING" : "LIVE"} · OPEN TO JOIN</Text>
                <Text style={styles.cardTitle}>{partyTitle(p)}</Text>
                {p.name && p.target?.name ? <Text style={styles.muted}>{p.target.name}</Text> : null}
                <Text style={styles.muted}>
                  Host {p.host?.display_name ?? "?"} · {p.member_count ?? 1} {(p.member_count ?? 1) === 1 ? "member" : "members"}{names}
                  {p.stack?.accepted_count ? ` · ${p.stack.accepted_count} subs` : ""}
                </Text>
                {vis ? <Text style={styles.muted}>{vis.altitude}° up now · {vis.hours_above_30} h above 30° tonight</Text> : null}
              </Pressable>
            );
          })}
        </View>
      ) : null}
      {!parties && error ? <Link href="/login"><Text style={styles.link}>Log in</Text></Link> : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg, padding: 16 },
  kicker: { color: colors.amber, letterSpacing: 1.2, fontSize: 11, fontWeight: "700" },
  title: { color: colors.ink, fontSize: 32, fontWeight: "700" },
  h: { color: colors.ink, fontSize: 18, fontWeight: "700", marginBottom: 8 },
  muted: { color: colors.muted },
  panel: { backgroundColor: colors.card, borderRadius: 12, padding: 12, marginTop: 12, borderWidth: 1, borderColor: colors.amber },
  card: { backgroundColor: colors.card, borderRadius: 12, padding: 12, marginTop: 10, borderWidth: 1, borderColor: colors.line },
  mine: { borderColor: colors.amber },
  cardTitle: { color: colors.ink, fontWeight: "700", fontSize: 17, marginVertical: 2 },
  button: { backgroundColor: colors.amber, borderRadius: 999, padding: 14, alignItems: "center", marginTop: 12 },
  buttonText: { color: colors.amberInk, fontWeight: "800", fontSize: 16 },
  link: { color: colors.amber, marginTop: 10 },
  error: { color: "#ff8a80", marginTop: 8 },
  input: { backgroundColor: "#0b141e", color: colors.ink, borderColor: colors.line, borderWidth: 1, borderRadius: 10, padding: 12, marginTop: 6 },
  row: { flexDirection: "row", gap: 10, marginTop: 10 },
  ghost: { flex: 1, borderColor: colors.line, borderWidth: 1, borderRadius: 999, padding: 12, alignItems: "center", minHeight: 48, justifyContent: "center" },
  ghostText: { color: colors.teal, fontWeight: "600" },
});
