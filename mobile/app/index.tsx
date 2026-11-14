import { Link, Redirect } from "expo-router";
import { useEffect, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { getToken } from "../src/api";
import { colors } from "../src/theme";

export default function Welcome() {
  const [ready, setReady] = useState(false);
  const [authed, setAuthed] = useState(false);
  useEffect(() => {
    getToken().then((token) => {
      setAuthed(Boolean(token));
      setReady(true);
    });
  }, []);
  if (!ready) return <View style={styles.screen} />;
  if (authed) return <Redirect href="/(tabs)/tonight" />;
  return (
    <View style={styles.screen}>
      <Text style={styles.kicker}>LIVE COLLABORATIVE STACKING</Text>
      <Text style={styles.title}>Everyone’s subs.{"\n"}One deeper master.</Text>
      <Text style={styles.lede}>
        StackTogether reads calibrated lights from your ASIAIR, matches them with everyone else on that patch of sky, and keeps a shared FITS master for PixInsight.
      </Text>
      <Link href="/party" asChild>
        <Pressable style={styles.button}><Text style={styles.buttonText}>Star Party</Text></Pressable>
      </Link>
      <Link href="/signup" asChild>
        <Pressable style={styles.ghost}><Text style={styles.ghostText}>Create account</Text></Pressable>
      </Link>
      <Link href="/login" asChild>
        <Pressable style={styles.ghost}><Text style={styles.ghostText}>I already have an account</Text></Pressable>
      </Link>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg, padding: 24, justifyContent: "center" },
  kicker: { color: colors.amber, letterSpacing: 1.4, fontSize: 12, fontWeight: "700" },
  title: { color: colors.ink, fontSize: 40, lineHeight: 44, marginTop: 12, fontWeight: "600" },
  lede: { color: colors.muted, fontSize: 16, marginVertical: 18 },
  button: { backgroundColor: colors.amber, borderRadius: 999, paddingVertical: 14, alignItems: "center" },
  buttonText: { color: colors.amberInk, fontWeight: "700" },
  ghost: { marginTop: 12, borderRadius: 999, paddingVertical: 14, alignItems: "center", borderWidth: 1, borderColor: colors.line },
  ghostText: { color: colors.ink },
});
