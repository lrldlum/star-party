// Profile: Rigs (create, edit, duplicate, delete, default) and the paired ASIAIR.
import { router, useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { Alert, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { api } from "../../src/api";
import { asiair, useAsiair } from "../../src/asiair/rn/controller";
import { fovText, type Rig, rigSubtitle } from "../../src/rigs";
import { colors, font } from "../../src/theme";
import { withV5 } from "../../src/v5/withV5";

function Profile() {
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [error, setError] = useState("");
  const a = useAsiair();

  const load = useCallback(async () => {
    try {
      setRigs((await api("/api/me/rigs")).rigs || []);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load your rigs.");
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  async function act(path: string, method = "POST") {
    try {
      await api(path, { method });
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work.");
    }
  }

  function remove(r: Rig) {
    Alert.alert(`Delete ${r.name}?`, "Subs and masters you already shot keep their rig details.", [
      { text: "Cancel", style: "cancel" },
      { text: "Delete", style: "destructive", onPress: () => act(`/api/me/rigs/${r.id}`, "DELETE") },
    ]);
  }

  return (
    <ScrollView style={s.screen} contentContainerStyle={{ paddingBottom: 40 }}>
      <Text style={s.title}>Profile</Text>
      <View style={s.head}>
        <Text style={s.section}>Rigs</Text>
        <Pressable style={s.add} onPress={() => router.push("/profile/rig")} accessibilityRole="button"><Text style={s.addText}>+ New rig</Text></Pressable>
      </View>
      <Text style={s.muted}>Your gear is private. Party members only see a rig's name, camera, scope and field of view on frames you shoot.</Text>
      {rigs.length === 0 ? (
        <View style={s.empty}>
          <Text style={s.emptyTitle}>No rigs yet</Text>
          <Text style={s.muted}>Add your camera and telescope so stacking and plate solving know your image scale.</Text>
        </View>
      ) : null}
      {rigs.map((r) => (
        <View key={r.id} style={[s.card, r.is_default && s.cardOn]}>
          <Pressable onPress={() => router.push({ pathname: "/profile/rig", params: { id: String(r.id) } })} accessibilityRole="button">
            <View style={s.rowBetween}>
              <Text style={s.name}>{r.name}</Text>
              {r.is_default ? <Text style={s.pill}>Default</Text> : null}
            </View>
            <Text style={s.muted}>{rigSubtitle(r)}</Text>
            <View style={s.stats}>
              <Stat v={`${r.computed.effective_focal_mm.toFixed(0)} mm`} l="Eff. focal" />
              <Stat v={`f/${r.computed.f_ratio.toFixed(1)}`} l="f-ratio" />
              <Stat v={`${r.computed.image_scale_arcsec_px.toFixed(2)}″`} l="per pixel" />
              <Stat v={fovText(r.computed)} l="Field of view" />
            </View>
          </Pressable>
          <View style={s.actions}>
            {!r.is_default ? <Pressable onPress={() => act(`/api/me/rigs/${r.id}/default`)}><Text style={s.link}>Make default</Text></Pressable> : null}
            <Pressable onPress={() => act(`/api/me/rigs/${r.id}/duplicate`)}><Text style={s.link}>Duplicate</Text></Pressable>
            <Pressable onPress={() => remove(r)}><Text style={[s.link, { color: colors.rose }]}>Delete</Text></Pressable>
          </View>
        </View>
      ))}
      <Text style={[s.section, { marginTop: 22 }]}>My ASIAIR</Text>
      <View style={s.card}>
        <Text style={s.name}>{a.pairedHost ? `Paired · ${a.pairedHost}` : "Not paired yet"}</Text>
        <Text style={s.muted}>Send to ASIAIR only ever writes to this device, into StarParty/… It never overwrites or deletes your files.</Text>
        {a.pairedHost ? <Pressable onPress={() => asiair.forgetPairedAsiair()}><Text style={s.link}>Forget this ASIAIR</Text></Pressable> : null}
      </View>
      {error ? <Text style={s.err}>{error}</Text> : null}
    </ScrollView>
  );
}

function Stat({ v, l }: { v: string; l: string }) {
  return (
    <View style={s.stat}>
      <Text style={s.statV}>{v}</Text>
      <Text style={s.statL}>{l}</Text>
    </View>
  );
}

const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "transparent", padding: 16 },
  title: { color: colors.ink, fontSize: 28, fontFamily: font.b, marginBottom: 8 },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginTop: 6 },
  section: { color: colors.ink, fontSize: 20, fontFamily: font.b },
  add: { minHeight: 44, borderRadius: 22, backgroundColor: colors.amber, paddingHorizontal: 16, alignItems: "center", justifyContent: "center" },
  addText: { color: colors.amberInk, fontFamily: font.b },
  muted: { fontFamily: font.r, color: colors.muted, marginTop: 6, lineHeight: 20 },
  empty: { borderWidth: 1, borderStyle: "dashed", borderColor: colors.line, borderRadius: 14, padding: 20, marginTop: 12 },
  emptyTitle: { color: colors.ink, fontSize: 18, fontFamily: font.b },
  card: { backgroundColor: colors.glass2, borderColor: colors.line, borderWidth: 1, borderRadius: 16, padding: 14, marginTop: 12 },
  cardOn: { borderColor: colors.amber },
  rowBetween: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  name: { color: colors.ink, fontSize: 17, fontFamily: font.b },
  pill: { color: colors.amber, borderColor: colors.amber, borderWidth: 1, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 2, fontFamily: font.b, fontSize: 12, overflow: "hidden" },
  stats: { flexDirection: "row", gap: 6, marginTop: 10 },
  stat: { flex: 1, backgroundColor: colors.field, borderRadius: 14, padding: 8 , fontSize: 16},
  statV: { color: colors.ink, fontFamily: font.b, fontSize: 14 },
  statL: { fontFamily: font.r, color: colors.muted, fontSize: 11, marginTop: 2 },
  actions: { flexDirection: "row", gap: 18, marginTop: 6 },
  link: { color: colors.teal, fontFamily: font.sb, paddingVertical: 8 },
  err: { fontFamily: font.r, color: colors.rose, marginTop: 10 },
});

export default withV5(Profile, { art: "app" });
