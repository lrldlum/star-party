import { Link, useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput } from "react-native";
import { api, getServer, setServer, setToken } from "../src/api";
import { colors } from "../src/theme";

export default function Login() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [server, setServerValue] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getServer().then(setServerValue);
  }, []);

  async function submit() {
    setError("");
    setBusy(true);
    try {
      if (server.trim()) await setServer(server.trim());
      const payload = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: email.trim(), password }),
      });
      // The server said yes: storage trouble must never turn that into an error on screen.
      try { await setToken(payload.token); } catch { /* kept in memory by setToken */ }
      router.replace("/(tabs)/tonight");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not log in.");
    } finally {
      setBusy(false);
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
        onChangeText={setServerValue}
        placeholder="https://example.trycloudflare.com"
        placeholderTextColor={colors.muted}
      />
      <Text style={styles.label}>Email</Text>
      <TextInput
        style={styles.input}
        autoCapitalize="none"
        autoCorrect={false}
        keyboardType="email-address"
        textContentType="username"
        value={email}
        onChangeText={setEmail}
      />
      <Text style={styles.label}>Password</Text>
      <TextInput style={styles.input} secureTextEntry textContentType="password" value={password} onChangeText={setPassword} onSubmitEditing={submit} />
      {error ? <Text style={styles.error}>{error}</Text> : null}
      <Pressable style={styles.button} onPress={submit} disabled={busy}>
        <Text style={styles.buttonText}>{busy ? "Logging in…" : "Log in"}</Text>
      </Pressable>
      <Link href="/signup" asChild>
        <Pressable style={styles.ghost}><Text style={styles.ghostText}>Create an account instead</Text></Pressable>
      </Link>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg, padding: 20 },
  label: { color: colors.muted, marginBottom: 6 },
  input: { backgroundColor: "#0b141e", color: colors.ink, borderColor: colors.line, borderWidth: 1, borderRadius: 10, padding: 12, marginBottom: 12 },
  button: { backgroundColor: colors.amber, borderRadius: 999, padding: 14, alignItems: "center", marginBottom: 12 },
  buttonText: { color: colors.amberInk, fontWeight: "700" },
  ghost: { borderColor: colors.line, borderWidth: 1, borderRadius: 999, padding: 12, alignItems: "center", marginBottom: 24 },
  ghostText: { color: colors.ink, fontWeight: "600" },
  error: { color: colors.rose, marginBottom: 10 },
});
