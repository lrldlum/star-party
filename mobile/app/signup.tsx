import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Switch, Text, TextInput, View } from "react-native";
import { api, getServer, setServer, setToken } from "../src/api";
import { colors } from "../src/theme";

export default function Signup() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [server, setServerValue] = useState("");
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  useEffect(() => {
    getServer().then(setServerValue);
  }, []);

  async function rememberServer() {
    await setServer(server.trim());
    setSaved("Server saved.");
    setError("");
  }

  async function submit() {
    setError("");
    setSaved("");
    try {
      if (server.trim()) await setServer(server.trim());
      const payload = await api("/api/auth/signup", {
        method: "POST",
        body: JSON.stringify({ email: email.trim(), password, display_name: name, share_consent: consent }),
      });
      // The server said yes: storage trouble must never turn that into an error on screen.
      try { await setToken(payload.token); } catch { /* kept in memory by setToken */ }
      router.replace("/(tabs)/tonight");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the account.");
    }
  }
  return (
    <ScrollView style={styles.screen} keyboardShouldPersistTaps="handled">
      <Text style={styles.label}>Server</Text>
      <TextInput
        style={styles.input}
        autoCapitalize="none"
        autoCorrect={false}
        keyboardType="url"
        value={server}
        onChangeText={(value) => { setServerValue(value); setSaved(""); }}
        placeholder="https://example.trycloudflare.com"
        placeholderTextColor={colors.muted}
      />
      <Pressable style={styles.ghost} onPress={rememberServer}><Text style={styles.ghostText}>Save server</Text></Pressable>
      {saved ? <Text style={styles.note}>{saved}</Text> : null}
      <Text style={styles.label}>Display name</Text>
      <TextInput style={styles.input} value={name} onChangeText={setName} placeholder="Alex at the pier" placeholderTextColor={colors.muted} />
      <Text style={styles.label}>Email</Text>
      <TextInput style={styles.input} autoCapitalize="none" autoCorrect={false} keyboardType="email-address" textContentType="username" value={email} onChangeText={setEmail} />
      <Text style={styles.label}>Password</Text>
      <TextInput style={styles.input} secureTextEntry textContentType="newPassword" value={password} onChangeText={setPassword} />
      <View style={styles.row}>
        <Switch value={consent} onValueChange={setConsent} />
        <Text style={styles.consent}>I agree that masters built from my subs can be shared with the other contributors and shown publicly.</Text>
      </View>
      {error ? <Text style={styles.error}>{error}</Text> : null}
      <Pressable style={styles.button} onPress={submit}><Text style={styles.buttonText}>Create account</Text></Pressable>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg, padding: 20 },
  label: { color: colors.muted, marginBottom: 6 },
  input: { backgroundColor: "#0b141e", color: colors.ink, borderColor: colors.line, borderWidth: 1, borderRadius: 10, padding: 12, marginBottom: 12 },
  row: { flexDirection: "row", gap: 10, alignItems: "center", marginBottom: 14 },
  consent: { color: colors.muted, flex: 1 },
  button: { backgroundColor: colors.amber, borderRadius: 999, padding: 14, alignItems: "center", marginBottom: 24 },
  buttonText: { color: colors.amberInk, fontWeight: "700" },
  ghost: { borderColor: colors.line, borderWidth: 1, borderRadius: 999, padding: 12, alignItems: "center", marginBottom: 12 },
  ghostText: { color: colors.ink, fontWeight: "600" },
  note: { color: colors.muted, marginBottom: 12 },
  error: { color: colors.rose, marginBottom: 10 },
});
