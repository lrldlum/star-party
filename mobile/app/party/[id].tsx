import { useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { Dimensions, Image, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { api, getServer, getToken } from "../../src/api";
import { colors } from "../../src/theme";
import { joinRig, type Rig } from "../../src/rigs";

export default function PartyRoom() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const [data, setData] = useState<any>(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [split, setSplit] = useState(50);
  const [server, setServerUrl] = useState("");
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [rigId, setRigId] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      setServerUrl(await getServer());
      setData(await api(`/api/parties/${id}`));
      setError("");
      if (!rigs.length) api("/api/me/rigs").then((r) => setRigs(r.rigs || [])).catch(() => {});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open the room.");
    }
  }, [id]);

  useEffect(() => {
    load();
    const timer = setInterval(load, 4000);
    let socket: WebSocket | null = null;
    (async () => {
      const base = await getServer();
      const token = await getToken();
      const wsBase = base.replace(/^http/, "ws");
      socket = new WebSocket(`${wsBase}/ws/parties/${id}${token ? `?token=${encodeURIComponent(token)}` : ""}`);
      socket.onmessage = () => load();
    })();
    return () => {
      clearInterval(timer);
      socket?.close();
    };
  }, [id, load]);

  async function send() {
    setError("");
    try {
      await api(`/api/parties/${id}/messages`, { method: "POST", body: JSON.stringify({ body: text }) });
      setText("");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send.");
    }
  }
  async function act(path: string, method = "POST") {
    try {
      await api(path, { method });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not stick.");
    }
  }

  if (!data) return <View style={styles.screen}><Text style={styles.muted}>{error || "Opening the room…"}</Text></View>;
  const party = data.party;
  const stack = party.stack;
  const hours = stack ? (stack.total_exposure / 3600).toFixed(2) : "0.00";
  const frameWidth = Dimensions.get("window").width - 32;
  return (
    <ScrollView style={styles.screen}>
      <Text style={styles.kicker}>{party.night_label.toUpperCase()} · {party.status.toUpperCase()}</Text>
      <Text style={styles.title}>{stack ? stack.name : "Star Party"}</Text>
      <View style={styles.frame}>
        {stack?.preview_url ? <Image source={{ uri: server + stack.preview_url }} style={styles.preview} /> : null}
        {stack?.before_url ? (
          <View style={[styles.before, { width: frameWidth * split / 100 }]}>
            <Image source={{ uri: server + stack.before_url }} style={{ width: frameWidth, height: 220 }} />
          </View>
        ) : null}
      </View>
      <Text style={styles.muted}>{hours} h · {stack ? stack.accepted_count : 0} subs · all filters{stack?.before_url ? " · drag the split between the last two masters" : ""}</Text>
      {stack?.before_url ? (
        <View style={styles.row}>
          <Pressable onPress={() => setSplit(Math.max(0, split - 10))}><Text style={styles.link}>Before</Text></Pressable>
          <Pressable onPress={() => setSplit(Math.min(100, split + 10))}><Text style={styles.link}>After</Text></Pressable>
        </View>
      ) : null}
      <Pressable style={styles.ghostButton} onPress={() => router.push({ pathname: "/master", params: { party: String(id) } })}
        accessibilityLabel="Open master tabs: Color, L, R, G, B, Ha, OIII, SII and Blend">
        <Text style={styles.ghostText}>Master tabs · Color, mono filters, Ha blend</Text>
      </Pressable>
      <Pressable style={styles.ghostButton} onPress={() => router.push({ pathname: "/sky", params: { party: String(id) } })}
        accessibilityLabel="Sky view: everyone's field of view on the target">
        <Text style={styles.ghostText}>Sky view · everyone's frames</Text>
      </Pressable>
      {party.status === "live" ? (
        <>
          <Text style={styles.h}>Shooting with</Text>
          {rigs.length ? (
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
              {rigs.map((r) => {
                const on = r.id === joinRig(rigs, rigId);
                return (
                  <Pressable key={r.id} onPress={() => setRigId(r.id)} accessibilityRole="radio" accessibilityState={{ checked: on }}
                    style={[styles.rigChip, on && styles.rigChipOn]}>
                    <Text style={[styles.body, on && { color: colors.amberInk, fontWeight: "700" }]}>{r.name}</Text>
                    <Text style={[styles.rigSub, on && { color: colors.amberInk }]}>{r.computed.label}</Text>
                  </Pressable>
                );
              })}
            </ScrollView>
          ) : (
            <Pressable onPress={() => router.push("/profile/rig")}><Text style={styles.link}>Add your rig (camera + scope) so frames get the right scale ›</Text></Pressable>
          )}
        </>
      ) : null}
      {party.status === "live" ? (
        <Pressable style={styles.button} onPress={() => router.push({ pathname: "/asiair", params: { party: String(id), name: stack ? stack.name : "Star Party stack", rig: String(joinRig(rigs, rigId) ?? "") } })}>
          <Text style={styles.buttonText}>Connect ASIAIR</Text>
        </Pressable>
      ) : null}
      <Text style={styles.h}>Leaderboard</Text>
      {data.leaderboard.map((row: any, index: number) => (
        <Text key={row.display_name} style={styles.body}>{index + 1}. {row.display_name} · {row.minutes} min · {row.sub_count} subs</Text>
      ))}
      <Text style={styles.h}>Chat</Text>
      {data.messages.map((message: any) => (
        <View key={message.id} style={styles.card}>
          <Text style={styles.muted}>{message.display_name} · {new Date(message.created_at).toLocaleTimeString()}</Text>
          <Text style={message.kind === "system" || message.deleted ? styles.system : styles.body}>{message.deleted ? "Removed by the host." : message.body}</Text>
          {message.kind === "chat" && party.is_host && !message.deleted ? (
            <View style={styles.row}>
              <Pressable onPress={() => act(`/api/parties/${id}/messages/${message.id}`, "DELETE")}><Text style={styles.link}>Delete</Text></Pressable>
              {message.user_id ? <Pressable onPress={() => act(`/api/parties/${id}/mute/${message.user_id}`)}><Text style={styles.link}>Mute</Text></Pressable> : null}
            </View>
          ) : null}
          {message.kind === "chat" && message.user_id ? (
            <Pressable onPress={() => act(`/api/parties/${id}/messages/${message.id}/report`)}><Text style={styles.link}>Report</Text></Pressable>
          ) : null}
        </View>
      ))}
      {party.status === "live" ? (
        <>
          <TextInput style={styles.input} value={text} onChangeText={setText} placeholder="Message the party" placeholderTextColor={colors.muted} />
          <Pressable style={styles.button} onPress={send}><Text style={styles.buttonText}>Send</Text></Pressable>
        </>
      ) : <Text style={styles.muted}>This party is archived. The chat and the master stay.</Text>}
      {error ? <Text style={styles.error}>{error}</Text> : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  rigChip: { minHeight: 56, borderRadius: 14, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 12, paddingVertical: 8, justifyContent: "center" },
  rigChipOn: { backgroundColor: colors.amber, borderColor: colors.amber },
  rigSub: { color: colors.muted, fontSize: 12, marginTop: 2 },
  screen: { flex: 1, backgroundColor: colors.bg, padding: 16 },
  kicker: { color: colors.amber, letterSpacing: 1.2, fontSize: 12, fontWeight: "700" },
  title: { color: colors.ink, fontSize: 30, fontWeight: "700", marginBottom: 8 },
  frame: { height: 220, backgroundColor: "#05080d", borderRadius: 12, overflow: "hidden" },
  preview: { width: "100%", height: 220 },
  before: { position: "absolute", left: 0, top: 0, bottom: 0, overflow: "hidden" },
  muted: { color: colors.muted, marginTop: 6 },
  h: { color: colors.ink, fontSize: 18, marginTop: 16, marginBottom: 6 },
  body: { color: colors.ink },
  system: { color: colors.teal },
  card: { paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: colors.line },
  row: { flexDirection: "row", gap: 16, marginTop: 4 },
  input: { backgroundColor: "#0b141e", color: colors.ink, borderColor: colors.line, borderWidth: 1, borderRadius: 10, padding: 12, marginTop: 10 },
  button: { backgroundColor: colors.amber, borderRadius: 999, padding: 12, alignItems: "center", marginVertical: 10 },
  buttonText: { color: colors.amberInk, fontWeight: "700" },
  ghostButton: { borderColor: colors.line, borderWidth: 1, borderRadius: 999, padding: 12, alignItems: "center", marginTop: 10, minHeight: 48, justifyContent: "center" },
  ghostText: { color: colors.teal, fontWeight: "600" },
  link: { color: colors.teal },
  error: { color: colors.rose },
});
