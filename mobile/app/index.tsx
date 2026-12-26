// Introduction / Welcome: unauthenticated visitors see Star Party first, then
// Sign in (and Create account when signup is available). A valid session skips
// this screen and opens the app.
import { Image as ExpoImage } from "expo-image";
import { Link, Redirect } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect, useState } from "react";
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { api, getToken, isSameOriginWeb } from "../src/api";
import { isDesktopHostShell } from "../src/hosting";
import { ReconnectBanner } from "../src/ReconnectBanner";
import { StarboardEntry } from "../src/Starboard";
import { colors, font, type } from "../src/theme";
import { WELCOME_KICKER, WELCOME_LEDE, WELCOME_WORKS_WITH } from "../src/welcomeCopy";
import { bg } from "../src/v5/art";
import { GhostButton, GlassCard, Icon, PrimaryButton, useScreenPadding } from "../src/v5/ui";
import {
  resolveWelcomeSession,
  setWelcomeVisible,
  signedInHome,
  signupEnabled,
  welcomeCopy,
  welcomeCtas,
  welcomeGate,
} from "../src/welcome";

const brandIcon = require("../assets/icon.png");

export default function Welcome() {
  return isDesktopHostShell() ? <StarboardEntry /> : <OriginalWelcome />;
}

function OriginalWelcome() {
  const [ready, setReady] = useState(false);
  const [authed, setAuthed] = useState(false);
  const pad = useScreenPadding({ top: true });
  const ctas = welcomeCtas(signupEnabled());
  useEffect(() => {
    let cancelled = false;
    resolveWelcomeSession({
      getToken,
      probeCookieSession: isSameOriginWeb()
        ? async () => {
            try {
              await api("/api/me");
              return true;
            } catch {
              return false;
            }
          }
        : undefined,
    }).then((session) => {
      if (cancelled) return;
      setAuthed(session);
      setReady(true);
    });
    return () => { cancelled = true; };
  }, []);
  const gate = welcomeGate({ ready, authed });
  useEffect(() => {
    setWelcomeVisible(gate === "welcome");
    return () => setWelcomeVisible(false);
  }, [gate]);
  if (gate === "loading") return <View style={styles.screen} />;
  if (gate === "app") return <Redirect href={signedInHome(false) as any} />;
  return (
    <View style={styles.screen} testID="welcome">
      <StatusBar style="light" />
      <ExpoImage source={bg.signin} contentFit="cover" style={StyleSheet.absoluteFill} pointerEvents="none" />
      <ScrollView style={{ flex: 1 }} contentContainerStyle={[styles.content, pad]} keyboardShouldPersistTaps="handled">
        <ReconnectBanner />
        <View style={styles.brandRow}>
          <Image source={brandIcon} style={styles.brandIcon} accessibilityIgnoresInvertColors />
          <Text style={styles.brandName}>Star Party</Text>
        </View>
        <Text style={styles.kicker}>{welcomeCopy.kicker}</Text>
        <Text style={[type.h1, styles.title]}>{welcomeCopy.title}</Text>
        <Text style={styles.lede}>{welcomeCopy.lede}</Text>
        <Text style={styles.worksWith} testID="welcome-works-with">{WELCOME_WORKS_WITH}</Text>
        <View style={styles.features} testID="welcome-features">
          {welcomeCopy.features.map((feature) => (
            <View key={feature.id} style={styles.feature} testID={`welcome-feature-${feature.id}`}>
              <View style={styles.featureIcon}>
                <Icon name={feature.icon} size={18} color={colors.pri2} />
              </View>
              <View style={styles.featureCopy}>
                <Text style={styles.featureTitle}>{feature.title}</Text>
                <Text style={styles.featureBody}>{feature.body}</Text>
              </View>
            </View>
          ))}
        </View>
        <GlassCard style={styles.card}>
          <Link href={ctas.signIn.href as any} asChild>
            <PrimaryButton title={ctas.signIn.title} testID={ctas.signIn.testID} />
          </Link>
          {ctas.createAccount ? (
            <Link href={ctas.createAccount.href as any} asChild>
              <GhostButton title={ctas.createAccount.title} height={50} tone={colors.ink} testID={ctas.createAccount.testID} />
            </Link>
          ) : null}
          <Link href={ctas.browse.href as any} asChild>
            <Pressable style={styles.browse} accessibilityRole="button" testID={ctas.browse.testID}>
              <Text style={styles.browseText}>{ctas.browse.title}</Text>
            </Pressable>
          </Link>
        </GlassCard>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg },
  content: { flexGrow: 1, maxWidth: 520, width: "100%", alignSelf: "center", paddingBottom: 28 },
  brandRow: { flexDirection: "row", alignItems: "center", gap: 12, marginTop: 8 },
  brandIcon: { width: 44, height: 44, borderRadius: 12 },
  brandName: { color: colors.ink, fontSize: 20, fontFamily: font.b },
  kicker: { ...type.label, color: colors.pri2, marginTop: 22 },
  title: { color: colors.ink, marginTop: 10 },
  lede: { color: colors.ink2, fontSize: 15, lineHeight: 21, fontFamily: font.r, marginTop: 12 },
  features: { marginTop: 20, gap: 12 },
  feature: { flexDirection: "row", gap: 12, alignItems: "flex-start" },
  featureIcon: {
    width: 36, height: 36, borderRadius: 10, alignItems: "center", justifyContent: "center",
    backgroundColor: colors.surf3, borderWidth: 1, borderColor: colors.hair,
  },
  featureCopy: { flex: 1, minWidth: 0 },
  featureTitle: { color: colors.ink, fontSize: 15, fontFamily: font.sb },
  featureBody: { color: colors.ink2, fontSize: 13, lineHeight: 18, fontFamily: font.r, marginTop: 2 },
  card: { gap: 12, marginTop: 22 },
  worksWith: { color: colors.ink2, fontSize: 13, lineHeight: 18, fontFamily: font.r, marginTop: 10 },
  browse: { alignItems: "center", paddingVertical: 6 },
  browseText: { color: colors.acc, fontSize: 15, fontFamily: font.sb },
});
