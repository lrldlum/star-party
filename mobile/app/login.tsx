// v5 Sign-in (01a / 01b): art background, glass form card with 56 pt fields, server disclosure + reachability chip,
// 56 pt primary. Honors a safe same-origin ?next= after signing in (web room links).
import { Image as ExpoImage } from "expo-image";
import { Link, useLocalSearchParams, useRouter } from "expo-router";
import { useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { api, isSameOriginWeb, setServer, setToken } from "../src/api";
import { afterAuthPath } from "../src/onboarding";
import { isDesktopHostShell } from "../src/hosting";
import { registerPushNotifications } from "../src/pushNotifications";
import { StarboardLogin } from "../src/Starboard";
import { colors, font, type } from "../src/theme";
import { bg } from "../src/v5/art";
import { ServerRow, useServerField } from "../src/v5/ServerRow";
import { ErrorRow, Field, GlassCard, PrimaryButton, useScreenPadding } from "../src/v5/ui";
import { useNightMode } from "../src/NightMode";

export function safeNext(next: unknown): string | null {
  return typeof next === "string" && /^\/(?!\/)[\w\-/?=&.%]*$/.test(next) ? next : null;
}

export default function Login() {
  useNightMode();
  const router = useRouter();
  const { next } = useLocalSearchParams<{ next?: string }>();
  const srv = useServerField();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pad = useScreenPadding();

  async function submit() {
    setError("");
    setBusy(true);
    try {
      if (srv.server.trim() && !isSameOriginWeb()) await setServer(srv.server.trim());
      const payload = await api("/api/auth/login", { method: "POST", body: JSON.stringify({ email: email.trim(), password }) });
      // The server said yes: storage trouble must never turn that into an error on screen.
      try { await setToken(payload.token); } catch { /* kept in memory by setToken */ }
      void registerPushNotifications();
      const fallback = safeNext(next) ?? (isDesktopHostShell() ? "/" : "/(tabs)/tonight");
      router.replace(afterAuthPath(payload, fallback) as any);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign in.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  if (isDesktopHostShell()) {
    return <StarboardLogin {...{ email, password, setEmail, setPassword, busy, error, submit }} />;
  }

  return (
    <View style={styles.screen} testID="login">
    <ExpoImage source={bg.signin} contentFit="cover" style={StyleSheet.absoluteFill} pointerEvents="none" />
    <ScrollView style={{ flex: 1 }} contentContainerStyle={[pad, { paddingTop: 20 }]} keyboardShouldPersistTaps="handled">
      <Text style={[type.h1, { color: colors.ink }]}>Welcome back</Text>
      <Text style={styles.lede}>Sign in to join tonight’s parties.</Text>
      <GlassCard style={styles.card}>
        <Field label="Email" autoCapitalize="none" autoCorrect={false} keyboardType="email-address" textContentType="username" value={email} onChangeText={setEmail} testID="login-email" placeholder="you@example.com" />
        <Field label="Password" secureTextEntry textContentType="password" value={password} onChangeText={setPassword} onSubmitEditing={submit} testID="login-password" placeholder="Password" />
        {error ? <ErrorRow text={error} testID="login-error" /> : null}
        <PrimaryButton title={busy ? "Signing in…" : "Sign in"} onPress={submit} busy={busy} testID="login-submit" style={{ marginTop: 8 }} />
        <ServerRow {...srv} />
      </GlassCard>
      <Link href="/signup" asChild>
        <Pressable style={styles.alt} accessibilityRole="button"><Text style={styles.altText}>New here? <Text style={{ color: colors.acc }}>Create an account</Text></Text></Pressable>
      </Link>
    </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg },
  lede: { color: colors.ink2, fontSize: 15, fontFamily: font.r, marginTop: 6 },
  card: { marginTop: 20, padding: 16, gap: 4, maxWidth: 520, width: "100%", alignSelf: "center" },
  alt: { alignItems: "center", paddingVertical: 18 },
  altText: { color: colors.ink2, fontSize: 15, fontFamily: font.sb },
});
