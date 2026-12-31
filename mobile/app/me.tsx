import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Image, Pressable, ScrollView, Text, View } from "react-native";
import { api, getToken } from "../src/api";
import { signOut } from "../src/session";
import { lockPortrait } from "../src/landscapeLock";
import { AppearanceToggle } from "../src/Appearance";
import { phone } from "../src/phoneTokens";
import { font } from "../src/theme";
import { themedSheet } from "../src/themedStyles";
import { TabErrorBoundary } from "../src/TabErrorBoundary";
import { taggedPosts } from "../src/communityFeed";
import { COMMUNITY_IMAGES } from "../src/communityImages";

const ROWS = [
  { label: "Profile", href: "/profile" },
  { label: "Account Security", href: "/settings" },
  { label: "Privacy", href: "/settings" },
  { label: "Language", href: "/settings" },
  { label: "Help", href: "/settings" },
  { label: "About", href: "/settings" },
] as const;

function MeScreen() {
  const router = useRouter();
  const [signedIn, setSignedIn] = useState(false);
  const [name, setName] = useState("");
  useEffect(() => { void lockPortrait(); }, []);
  useEffect(() => {
    let live = true;
    void getToken().then(async (token) => {
      if (!live) return;
      setSignedIn(!!token);
      if (!token) return;
      try {
        const me = await api("/api/me");
        if (live) setName(me?.user?.display_name || "Signed in");
      } catch { /* stay signed in with a generic label */ }
    });
    return () => { live = false; };
  }, []);

  return (
    <ScrollView style={styles.screen} contentContainerStyle={styles.content} testID="me-screen">
      <View style={styles.head}>
        <View style={styles.avatar}><Text style={styles.avatarText}>{(name || "SP").slice(0, 1)}</Text></View>
        <View style={{ flex: 1 }}>
          <Text style={styles.name}>{signedIn ? (name || "Signed in") : "Guest"}</Text>
          <Text style={styles.sub}>{signedIn ? "Session stays on this device" : "Sign in to keep your rigs and parties"}</Text>
        </View>
        <AppearanceToggle compact />
      </View>
      {signedIn ? null : (
        <Pressable style={styles.login} onPress={() => router.push("/login")} testID="me-login" accessibilityRole="button">
          <Text style={styles.loginText}>Log in</Text>
        </Pressable>
      )}
      <View style={styles.group}>
        {ROWS.map((row) => (
          <Pressable key={row.label} style={styles.row} onPress={() => router.push(row.href as never)} testID={`me-row-${row.label.toLowerCase().replace(/\s+/g, "-")}`}>
            <Text style={styles.rowText}>{row.label}</Text>
            <Text style={styles.chev}>›</Text>
          </Pressable>
        ))}
      </View>
      {signedIn ? (
        <View testID="me-tagged-in" style={{ gap: 8 }}>
          <Text style={styles.section}>Tagged in</Text>
          {taggedPosts(name).map((post) => (
            <Pressable key={post.id} style={styles.tagged} onPress={() => router.push(`/community/${post.id}` as never)} testID={`me-tagged-${post.id}`}>
              <Image source={COMMUNITY_IMAGES[post.image]} style={styles.taggedImage} />
              <View style={{ flex: 1 }}>
                <Text style={styles.rowText}>{post.target} · SAMPLE</Text>
                <Text style={styles.sub}>{post.partyName || post.title}</Text>
              </View>
            </Pressable>
          ))}
        </View>
      ) : null}
      {signedIn ? (
        <Pressable style={styles.signOut} onPress={async () => { await signOut(); router.replace("/login"); }} testID="me-sign-out">
          <Text style={styles.signOutText}>Sign Out</Text>
        </Pressable>
      ) : null}
    </ScrollView>
  );
}

export default function MeRoute() {
  return <TabErrorBoundary name="Me"><MeScreen /></TabErrorBoundary>;
}

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: phone.canvas },
  content: { padding: 16, gap: 14, paddingBottom: 28 },
  head: { flexDirection: "row", alignItems: "center", gap: 12 },
  avatar: { width: 56, height: 56, borderRadius: 28, backgroundColor: phone.selected, alignItems: "center", justifyContent: "center" },
  avatarText: { color: phone.ink, fontFamily: font.b, fontSize: 22 },
  name: { color: phone.ink, fontFamily: font.b, fontSize: 20 },
  sub: { color: phone.muted, fontFamily: font.r, fontSize: 12 },
  login: { minHeight: 48, borderRadius: 24, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center" },
  loginText: { color: phone.amberInk, fontFamily: font.b, fontSize: 16 },
  group: { backgroundColor: phone.surface, borderRadius: 14, borderWidth: 1, borderColor: phone.line, overflow: "hidden" },
  row: { minHeight: 48, paddingHorizontal: 14, flexDirection: "row", alignItems: "center", justifyContent: "space-between", borderBottomWidth: 1, borderBottomColor: phone.line },
  rowText: { color: phone.ink, fontFamily: font.sb, fontSize: 15 },
  chev: { color: phone.muted, fontSize: 20 },
  signOut: { minHeight: 44, alignItems: "center", justifyContent: "center" },
  signOutText: { color: phone.live, fontFamily: font.sb, fontSize: 15 },
  section: { color: phone.ink, fontFamily: font.b, fontSize: 16 },
  tagged: { flexDirection: "row", gap: 10, alignItems: "center", backgroundColor: phone.surface, borderRadius: 12, padding: 8, borderWidth: 1, borderColor: phone.line },
  taggedImage: { width: 56, height: 56, borderRadius: 8 },
}));
