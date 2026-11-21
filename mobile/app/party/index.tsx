// Star Party home: every open party (yours first), and Create party on any target.
// Create: search Messier / NGC / IC / names, take the target read from your ASIAIR, or type RA / Dec.
// Voting is optional ("Let everyone vote instead").
import { Link, useFocusEffect, useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { useAsiair } from "../../src/asiair/rn/controller";
import { createParty, listOpenParties, partyTitle, suggestTarget, type PartySummary, type TargetCard } from "../../src/parties";
import { TargetSearch } from "../../src/TargetSearch";
import { colors } from "../../src/theme";

export default function PartyList() {
  const router = useRouter();
  const s = useAsiair();
  const [parties, setParties] = useState<PartySummary[] | null>(null);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [suggestion, setSuggestion] = useState<TargetCard | null>(null);

  const load = useCallback(async () => {
    try {
      setParties(await listOpenParties());
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load parties.");
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  async function openCreate() {
    setCreating(true);
    if (s.groups.length) suggestTarget(s.groups).then(setSuggestion).catch(() => {});
  }

  function open(p: PartySummary) {
    router.push(p.status === "voting" ? { pathname: "/party/vote", params: { id: String(p.id) } } : { pathname: "/party/[id]", params: { id: String(p.id) } });
  }

  async function create(target: { name?: string; ra?: number; dec?: number } | null, voting = false) {
    setBusy(true);
    setError("");
    try {
      const p = await createParty(target, voting);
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
      <Text style={styles.muted}>Join as many as you like. Each party stacks its own target.</Text>
      {creating ? (
        <View style={styles.panel} testID="create-panel">
          <Text style={styles.h}>New party · pick the target</Text>
          <TargetSearch suggestion={suggestion} busy={busy} cta="Start party" onPick={(t) => create(t)} />
          <Pressable onPress={() => create(null, true)} disabled={busy} testID="create-vote"><Text style={styles.link}>Let everyone vote on the target instead</Text></Pressable>
          <Pressable onPress={() => setCreating(false)}><Text style={styles.link}>Cancel</Text></Pressable>
        </View>
      ) : (
        <Pressable style={styles.button} onPress={openCreate} testID="create-party"><Text style={styles.buttonText}>Create party</Text></Pressable>
      )}
      {error ? <Text style={styles.error}>{error}</Text> : null}
      {parties === null && !error ? <Text style={styles.muted}>Loading parties…</Text> : null}
      {parties && !parties.length ? <Text style={styles.muted}>No party is open. Create one on any target.</Text> : null}
      {(parties || []).map((p) => {
        const vis = p.target?.visibility;
        return (
          <Pressable key={p.id} style={[styles.card, p.is_member && styles.mine]} onPress={() => open(p)} testID={`party-${p.id}`} accessibilityRole="button">
            <Text style={styles.kicker}>{p.status === "voting" ? "VOTING" : "LIVE"}{p.is_member ? " · YOU'RE IN" : ""}</Text>
            <Text style={styles.cardTitle}>{partyTitle(p)}</Text>
            <Text style={styles.muted}>
              Host {p.host?.display_name ?? "?"} · {p.member_count ?? 1} {(p.member_count ?? 1) === 1 ? "member" : "members"}
              {p.stack?.accepted_count ? ` · ${p.stack.accepted_count} subs` : ""}
            </Text>
            {vis ? <Text style={styles.muted}>{vis.altitude}° up now · {vis.hours_above_30} h above 30° tonight</Text> : null}
          </Pressable>
        );
      })}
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
});
