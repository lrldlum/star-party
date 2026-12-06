// The ballot for one voting party (/party/vote?id=N). Voting is optional: most parties start live on a picked target.
import { Link, useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { useFocusEffect } from "expo-router";
import { api } from "../../src/api";
import { isDesktopHostShell } from "../../src/hosting";
import { colors, font } from "../../src/theme";
import { parseRaDec } from "../../src/coords";
import { withV5 } from "../../src/v5/withV5";

function PartyVote() {
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id?: string }>();
  const [party, setParty] = useState<any>(null);
  const [name, setName] = useState("");
  const [ra, setRa] = useState("");
  const [dec, setDec] = useState("");
  const [error, setError] = useState("");
  const [lat, setLat] = useState("");
  const [lon, setLon] = useState("");

  const load = useCallback(async () => {
    try {
      const payload = id ? { party: await api(`/api/parties/${encodeURIComponent(String(id))}`).then((r) => r.party) } : await api("/api/parties/current");
      if (payload.party && payload.party.status !== "voting") {
        router.replace(`/party/${payload.party.id}`);
        return;
      }
      setParty(payload.party);
      if (payload.party?.viewer_location) {
        setLat(String(payload.party.viewer_location.latitude));
        setLon(String(payload.party.viewer_location.longitude));
      }
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in to join the vote.");
    }
  }, [router, id]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  async function vote(id: number) {
    setError("");
    try {
      const next = await api(`/api/parties/${party.id}/votes`, { method: "POST", body: JSON.stringify({ nomination_id: id }) });
      setParty(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not vote.");
    }
  }
  async function nominate() {
    setError("");
    try {
      let body: Record<string, unknown> = { name };
      if (ra.trim() || dec.trim()) {
        const p = parseRaDec(ra, dec);
        if ("error" in p) return setError(p.error);
        body = { name: name.trim() || `RA ${p.ra.toFixed(3)} Dec ${p.dec.toFixed(3)}`, ra: p.ra, dec: p.dec };
      }
      const next = await api(`/api/parties/${party.id}/nominations`, { method: "POST", body: JSON.stringify(body) });
      setParty(next);
      setName("");
      setRa("");
      setDec("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not nominate.");
    }
  }
  async function savePlace() {
    try {
      await api("/api/me/location", { method: "PUT", body: JSON.stringify({ latitude: Number(lat), longitude: Number(lon) }) });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Location needs a signed-in account.");
    }
  }
  async function closeVote() {
    const next = await api(`/api/parties/${party.id}/close-voting`, { method: "POST" });
    router.replace(`/party/${next.id}`);
  }

  if (!party) {
    return (
      <View style={styles.screen}>
        <Text style={styles.title}>Star Party</Text>
        <Text style={styles.muted}>{error || "Sign in and this opens tonight's ballot."}</Text>
        <Link href="/login"><Text style={styles.link}>Log in</Text></Link>
      </View>
    );
  }
  const closes = new Date(party.vote_closes_at).toLocaleString();
  return (
    <ScrollView style={styles.screen}>
      <Text style={styles.kicker}>{party.night_label.toUpperCase()}</Text>
      <Text style={styles.title}>Star Party</Text>
      <Text style={styles.muted}>One vote. Closes {closes}. The leader is highlighted.</Text>
      <Text style={styles.label}>Your latitude / longitude</Text>
      <View style={styles.row}>
        <TextInput style={[styles.input, { flex: 1 }]} value={lat} onChangeText={setLat} placeholder="34.0" placeholderTextColor={colors.muted} />
        <TextInput style={[styles.input, { flex: 1 }]} value={lon} onChangeText={setLon} placeholder="-118.2" placeholderTextColor={colors.muted} />
      </View>
      <Pressable style={styles.ghost} onPress={savePlace}><Text style={styles.ghostText}>Save location</Text></Pressable>
      {party.nominations.map((item: any) => {
        const leading = item.id === party.leading_id && item.votes > 0;
        const sky = item.visibility ? `${item.visibility.altitude}° now · ${item.visibility.hours_above_30} h above 30°` : "Add a location to see altitude";
        return (
          <View key={item.id} style={[styles.card, leading && styles.lead]}>
            <Text style={styles.cardTitle}>{item.name}{leading ? " · leading" : ""}</Text>
            <Text style={styles.muted}>{sky}</Text>
            <Text style={styles.muted}>{item.votes} {item.votes === 1 ? "vote" : "votes"}</Text>
            <Pressable style={styles.button} onPress={() => vote(item.id)}><Text style={styles.buttonText}>{item.mine ? "Your vote" : "Vote"}</Text></Pressable>
          </View>
        );
      })}
      <Text style={styles.label}>Nominate</Text>
      <TextInput style={styles.input} value={name} onChangeText={setName} placeholder="M13 or M42" placeholderTextColor={colors.muted} />
      <View style={{ flexDirection: "row", gap: 8 }}>
        <TextInput style={[styles.input, { flex: 1 }]} value={ra} onChangeText={setRa} autoCorrect={false} autoCapitalize="none" keyboardType="numbers-and-punctuation"
          placeholder="RA 05h35m17s / 83.82" placeholderTextColor={colors.muted} testID="nominate-ra" accessibilityLabel="Right ascension" />
        <TextInput style={[styles.input, { flex: 1 }]} value={dec} onChangeText={setDec} autoCorrect={false} autoCapitalize="none" keyboardType="numbers-and-punctuation"
          placeholder={"Dec -05°23'28\" / -5.39"} placeholderTextColor={colors.muted} testID="nominate-dec" accessibilityLabel="Declination" />
      </View>
      <Pressable style={styles.ghost} onPress={nominate}><Text style={styles.ghostText}>Add target</Text></Pressable>
      {party.is_host && isDesktopHostShell() ? <Pressable style={styles.button} onPress={closeVote}><Text style={styles.buttonText}>Close voting</Text></Pressable> : null}
      {error ? <Text style={styles.error}>{error}</Text> : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "transparent", padding: 16 },
  kicker: { color: colors.amber, letterSpacing: 1.2, fontSize: 12, fontFamily: font.b },
  title: { color: colors.ink, fontSize: 32, fontFamily: font.b },
  muted: { fontFamily: font.r, color: colors.muted },
  label: { fontFamily: font.r, color: colors.muted, marginTop: 12, marginBottom: 6 },
  row: { flexDirection: "row", gap: 8 },
  input: { fontFamily: font.r, backgroundColor: colors.field, color: colors.ink, borderColor: colors.fieldLine, borderWidth: 1, borderRadius: 14, paddingHorizontal: 16, paddingVertical: 14, marginBottom: 8 , fontSize: 16},
  card: { backgroundColor: colors.glass2, borderRadius: 16, padding: 12, marginTop: 10, borderWidth: 1, borderColor: colors.line },
  lead: { borderColor: colors.amber },
  cardTitle: { color: colors.ink, fontFamily: font.b, fontSize: 16 },
  button: { backgroundColor: colors.amber, borderRadius: 26, paddingHorizontal: 18, alignItems: "center", marginTop: 8 , minHeight: 52, justifyContent: "center", shadowColor: colors.pri, shadowOpacity: 0.3, shadowRadius: 10, shadowOffset: { width: 0, height: 6 }},
  buttonText: { color: colors.amberInk, fontFamily: font.b },
  ghost: { borderColor: colors.line, borderWidth: 1, borderRadius: 999, padding: 12, alignItems: "center", marginTop: 8 },
  ghostText: { fontFamily: font.r, color: colors.ink },
  error: { fontFamily: font.r, color: colors.rose, marginTop: 8 },
  link: { fontFamily: font.r, color: colors.teal, marginTop: 12 },
});

export default withV5(PartyVote, { art: "app" });
