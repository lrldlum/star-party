// Connect ASIAIR: join its Wi-Fi, find it, confirm the shares.
import { useLocalSearchParams, useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { ActivityIndicator, Linking, Platform, Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { asiair, useAsiair } from "../../src/asiair/rn/controller";
import { isAsiairSsid } from "../../src/asiair/discovery";
import { styles } from "../../src/asiair/rn/styles";
import { colors } from "../../src/theme";

export default function ConnectAsiair() {
  const router = useRouter();
  const { party, name, host, rig } = useLocalSearchParams<{ party?: string; name?: string; host?: string; rig?: string }>();
  const s = useAsiair();
  const [manual, setManual] = useState(host ? String(host) : "");
  const [ssid, setSsid] = useState("");
  const [password, setPassword] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    asiair.refreshWifi();
    if (party) asiair.usePartyStack(String(party), name ? String(name) : undefined, rig ? Number(rig) : null).catch((e) => setNote(`Party stack: ${e.message}`));
  }, [party, name, rig]);

  const onAsiairWifi = isAsiairSsid(s.wifi?.ssid);

  async function join() {
    setNote("");
    try {
      const { joinAsiairWifi } = await import("../../src/asiair/rn/network");
      await joinAsiairWifi(ssid.trim() || null, password || null);
      await asiair.refreshWifi();
      setNote("Joined. If the phone says “No internet”, stay connected.");
    } catch (e) {
      setNote(`Could not join from the app (${(e as Error).message}). Use Wi-Fi settings instead.`);
    }
  }

  async function find() {
    setNote("");
    const ok = await asiair.discover(manual.trim() || undefined);
    if (ok) await asiair.list();
  }

  return (
    <ScrollView style={styles.screen} contentContainerStyle={{ paddingBottom: 48 }}>
      <Text style={styles.kicker}>ASIAIR SETUP</Text>
      <Text style={styles.title}>{s.phase === "connected" ? "ASIAIR found" : "Join your ASIAIR's Wi-Fi"}</Text>
      <Text style={styles.muted}>Your subs copy to this phone straight off the ASIAIR over its own Wi-Fi. Star Party only reads; it never changes or deletes anything on the ASIAIR.</Text>

      {s.phase !== "connected" ? (
        <>
          <View style={styles.card}>
            <Step n={1} title="Turn on your ASIAIR" body="Wait about a minute for its Wi-Fi to start." />
            <Step n={2} title="Join its Wi-Fi network" body={`Pick the network that starts with “ASIAIR_”.${s.wifi?.ssid ? ` Now on: ${s.wifi.ssid}` : ""}`} done={onAsiairWifi} />
            <Step n={3} title="Find it" body="Star Party checks 10.0.0.1, then Bonjour, then your network." />
          </View>
          <Text style={styles.label}>Wi-Fi name (optional; blank = any ASIAIR_ network on iPhone)</Text>
          <TextInput style={styles.input} autoCapitalize="none" placeholder="ASIAIR_7F2A" placeholderTextColor={colors.muted} value={ssid} onChangeText={setSsid} />
          <Text style={styles.label}>Wi-Fi password (blank if none)</Text>
          <TextInput style={styles.input} autoCapitalize="none" secureTextEntry value={password} onChangeText={setPassword} />
          <Pressable style={styles.ghost} onPress={join}><Text style={styles.ghostText}>Join ASIAIR Wi-Fi</Text></Pressable>
          <Pressable style={styles.ghost} onPress={() => (Platform.OS === "ios" ? Linking.openURL("App-Prefs:WIFI").catch(() => Linking.openSettings()) : Linking.sendIntent("android.settings.WIFI_SETTINGS").catch(() => Linking.openSettings()))}>
            <Text style={styles.ghostText}>Open Wi-Fi settings</Text>
          </Pressable>
          <Text style={styles.label}>ASIAIR address (only if it is not found)</Text>
          <TextInput style={styles.input} autoCapitalize="none" keyboardType="numbers-and-punctuation" placeholder="10.0.0.1 or 192.168.1.40" placeholderTextColor={colors.muted} value={manual} onChangeText={setManual} />
          <Pressable style={styles.button} onPress={find} disabled={s.phase === "discovering"}>
            {s.phase === "discovering" ? <ActivityIndicator color={colors.amberInk} /> : <Text style={styles.buttonText}>Find my ASIAIR</Text>}
          </Pressable>
        </>
      ) : (
        <>
          <View style={styles.card}>
            <Step title="Connected" body={`${s.host} · found by ${s.via}`} done />
            <Step title="Local network allowed" body="Star Party can reach your ASIAIR" done />
            <Step title="Storage" body={s.shares.join(", ")} done />
            <Step title={s.listing ? "Looking for subs…" : `${s.groups.reduce((n, g) => n + g.count, 0)} light subs`} body={s.groups[0] ? `${s.groups[0].target} · ${s.groups[0].night}` : "Autorun/Light and Plan/Light"} done={!s.listing} />
            <Step title="Party stack" body={s.stackName ? `${s.stackName} (uploads go here)` : "Open this from a party to send subs to its stack"} done={!!s.stackId} />
          </View>
          <Pressable style={styles.button} onPress={() => router.push("/asiair/subs")}><Text style={styles.buttonText}>See subs</Text></Pressable>
          <Pressable style={styles.ghost} onPress={() => asiair.disconnect()}><Text style={styles.ghostText}>Choose another ASIAIR</Text></Pressable>
        </>
      )}
      {s.error ? <Text style={styles.error}>{s.error}</Text> : null}
      {note ? <Text style={styles.note}>{note}</Text> : null}
      {s.steps.length ? (
        <View style={[styles.card, { marginTop: 16 }]}>
          <Text style={styles.label}>What Star Party tried</Text>
          {s.steps.map((st, i) => (
            <Text key={i} style={st.ok ? styles.okLine : styles.mutedSmall}>{st.ok ? "✓" : "·"} {st.method} {st.host}: {st.detail}</Text>
          ))}
        </View>
      ) : null}
    </ScrollView>
  );
}

function Step({ n, title, body, done }: { n?: number; title: string; body: string; done?: boolean }) {
  return (
    <View style={styles.step}>
      <View style={[styles.dot, done && styles.dotDone]}><Text style={done ? styles.dotDoneText : styles.dotText}>{done ? "✓" : n ?? "·"}</Text></View>
      <View style={{ flex: 1 }}>
        <Text style={styles.stepTitle}>{title}</Text>
        <Text style={styles.mutedSmall}>{body}</Text>
      </View>
    </View>
  );
}
