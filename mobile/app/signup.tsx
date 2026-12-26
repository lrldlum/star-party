// v5 Create account: same glass form as sign-in (56 pt fields, server disclosure, consent row, 56 pt primary).
import { Image as ExpoImage } from "expo-image";
import { Link, useRouter } from "expo-router";
import { useState } from "react";
import { Pressable, ScrollView, StyleSheet, Switch, Text, View } from "react-native";
import { api, isSameOriginWeb, setServer, setToken } from "../src/api";
import { afterAuthPath } from "../src/onboarding";
import { colors, font, type } from "../src/theme";
import { bg } from "../src/v5/art";
import { ServerRow, useServerField } from "../src/v5/ServerRow";
import { ErrorRow, Field, GlassCard, PrimaryButton, useScreenPadding } from "../src/v5/ui";

export default function Signup() {
  const router = useRouter();
  const srv = useServerField();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pad = useScreenPadding();

  async function submit() {
    setError("");
    setBusy(true);
    try {
      if (srv.server.trim() && !isSameOriginWeb()) await setServer(srv.server.trim());
      const payload = await api("/api/auth/signup", {
        method: "POST",
        body: JSON.stringify({ email: email.trim(), password, display_name: name, share_consent: consent }),
      });
      // The server said yes: storage trouble must never turn that into an error on screen.
      try { await setToken(payload.token); } catch { /* kept in memory by setToken */ }
      const { registerPushNotifications } = await import("../src/pushNotifications");
      void registerPushNotifications();
      router.replace(afterAuthPath(payload, "/onboarding") as never);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the account.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <View style={styles.screen} testID="signup">
    <ExpoImage source={bg.signin} contentFit="cover" style={StyleSheet.absoluteFill} pointerEvents="none" />
    <ScrollView style={{ flex: 1 }} contentContainerStyle={[pad, { paddingTop: 20 }]} keyboardShouldPersistTaps="handled">
      <Text style={[type.h1, { color: colors.ink }]}>Join Star Party</Text>
      <Text style={styles.lede}>One account for every party, on the phone and on the web.</Text>
      <GlassCard style={styles.card}>
        <Field label="Display name" value={name} onChangeText={setName} placeholder="Alex at the pier" testID="signup-name" />
        <Field label="Email" autoCapitalize="none" autoCorrect={false} keyboardType="email-address" textContentType="username" value={email} onChangeText={setEmail} placeholder="you@example.com" testID="signup-email" />
        <Field label="Password" secureTextEntry textContentType="newPassword" value={password} onChangeText={setPassword} placeholder="Password" testID="signup-password" />
        <View style={styles.row}>
          <Switch value={consent} onValueChange={setConsent} trackColor={{ true: colors.acc, false: colors.surf3 }} />
          <Text style={styles.consent}>I agree that masters built from my subs can be shared with the other contributors and shown publicly.</Text>
        </View>
        {error ? <ErrorRow text={error} testID="signup-error" /> : null}
        <PrimaryButton title={busy ? "Creating…" : "Create account"} onPress={submit} busy={busy} style={{ marginTop: 8 }} testID="signup-submit" />
        <ServerRow {...srv} />
      </GlassCard>
      <Link href="/login" asChild>
        <Pressable style={styles.alt} accessibilityRole="button"><Text style={styles.altText}>Already have an account? <Text style={{ color: colors.acc }}>Sign in</Text></Text></Pressable>
      </Link>
    </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg },
  lede: { color: colors.ink2, fontSize: 15, fontFamily: font.r, marginTop: 6 },
  card: { marginTop: 20, padding: 16, gap: 4, maxWidth: 520, width: "100%", alignSelf: "center" },
  row: { flexDirection: "row", gap: 12, alignItems: "center", marginVertical: 8 },
  consent: { color: colors.ink2, flex: 1, fontSize: 13, lineHeight: 18, fontFamily: font.r },
  alt: { alignItems: "center", paddingVertical: 18 },
  altText: { color: colors.ink2, fontSize: 15, fontFamily: font.sb },
});
