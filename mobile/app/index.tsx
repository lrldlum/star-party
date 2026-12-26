// v5 Welcome (01a language): sign-in art with the scrim baked in, brand h1, glass card with the three ways in.
import { Image as ExpoImage } from "expo-image";
import { Link, Redirect } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { isDesktopHostShell } from "../src/hosting";
import { StarboardHome } from "../src/Starboard";
import { getToken } from "../src/api";
import { ReconnectBanner } from "../src/ReconnectBanner";
import { colors, font, type } from "../src/theme";
import { WELCOME_KICKER, WELCOME_LEDE, WELCOME_WORKS_WITH } from "../src/welcomeCopy";
import { bg } from "../src/v5/art";
import { GhostButton, GlassCard, PrimaryButton, useScreenPadding } from "../src/v5/ui";

export default function Welcome() {
  return isDesktopHostShell() ? <StarboardHome /> : <OriginalWelcome />;
}

function OriginalWelcome() {
  const [ready, setReady] = useState(false);
  const [authed, setAuthed] = useState(false);
  const pad = useScreenPadding({ top: true });
  useEffect(() => {
    getToken().then((token) => {
      setAuthed(Boolean(token));
      setReady(true);
    });
  }, []);
  if (!ready) return <View style={styles.screen} />;
  if (authed) return <Redirect href="/(tabs)/tonight" />;
  return (
    <View style={styles.screen} testID="welcome">
      <StatusBar style="light" />
      <ExpoImage source={bg.signin} contentFit="cover" style={StyleSheet.absoluteFill} pointerEvents="none" />
      <View style={[styles.content, pad]}>
        <ReconnectBanner />
        <View style={{ flex: 1 }} />
        <Text style={styles.kicker}>{WELCOME_KICKER}</Text>
        <Text style={[type.h1, styles.title]}>Everyone’s subs.{"\n"}One deeper master.</Text>
        <Text style={styles.lede}>{WELCOME_LEDE}</Text>
        <Text style={styles.worksWith} testID="welcome-works-with">{WELCOME_WORKS_WITH}</Text>
        <GlassCard style={{ gap: 12, marginTop: 20 }}>
          <Link href="/login" asChild>
            <PrimaryButton title="Sign in" testID="welcome-signin" />
          </Link>
          <Link href="/signup" asChild>
            <GhostButton title="Create account" height={50} tone={colors.ink} testID="welcome-signup" />
          </Link>
          <Link href="/party" asChild>
            <Pressable style={styles.browse} accessibilityRole="button" testID="welcome-browse"><Text style={styles.browseText}>Browse live parties</Text></Pressable>
          </Link>
        </GlassCard>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg },
  content: { flex: 1, maxWidth: 520, width: "100%", alignSelf: "center" },
  kicker: { ...type.label, color: colors.pri },
  title: { color: colors.ink, marginTop: 10 },
  lede: { color: colors.ink2, fontSize: 15, lineHeight: 21, fontFamily: font.r, marginTop: 12 },
  worksWith: { color: colors.ink2, fontSize: 13, lineHeight: 18, fontFamily: font.r, marginTop: 10 },
  browse: { alignItems: "center", paddingVertical: 6 },
  browseText: { color: colors.acc, fontSize: 15, fontFamily: font.sb },
});
