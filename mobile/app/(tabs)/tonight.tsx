import { Link, useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { useFocusEffect } from "expo-router";
import { api, ApiError, getToken, setToken } from "../../src/api";
import { needsOnboarding } from "../../src/onboarding";
import { labelsFor } from "../../src/ecosystems";

import { signOut } from "../../src/session";
import { colors, font } from "../../src/theme";
import { TonightSkyCard } from "../../src/TonightSkyCard";
import { FramingLockCard } from "../../src/phase2/cards";
import { withV5 } from "../../src/v5/withV5";
import { themedSheet } from "../../src/themedStyles";

/** Lower-case a button label inside a sentence, but keep product names like N.I.N.A. as written. */
function sentenceLabel(label: string): string {
  return /[A-Z]\.[A-Z]/.test(label) ? label : label.toLowerCase();
}


function Tonight() {
  const router = useRouter();
  const [me, setMe] = useState<any>(null);
  const [subs, setSubs] = useState<any[]>([]);
  const [notes, setNotes] = useState<any[]>([]);
  const [partyId, setPartyId] = useState<number | null>(null);
  const [framing, setFraming] = useState<any>(null);
  const [error, setError] = useState("");
  const load = useCallback(async function loadNight(retried = false): Promise<void> {
    const token = await getToken();
    if (!token) {
      router.replace("/");
      return;
    }
    try {
      const [profile, mine, notifications] = await Promise.all([
        api("/api/me"),
        api("/api/me/subs?limit=12"),
        api("/api/me/notifications"),
      ]);
      if (needsOnboarding(profile)) {
        router.replace("/onboarding");
        return;
      }
      setMe(profile);
      setSubs(mine.subs);
      setNotes(notifications.notifications.slice(0, 3));
      api("/api/parties?status=active").then(async (p) => {
        const first = p.parties?.[0];
        setPartyId(first?.id ?? null);
        if (first?.id) {
          const room = await api(`/api/parties/${first.id}`);
          setFraming(room.party?.framing ?? null);
        } else setFraming(null);
      }).catch(() => {});
      setError("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        const current = await getToken();
        if (err.sentToken && current === err.sentToken) {
          // The server rejected the very token we hold: expired or revoked. Drop it and offer log in again.
          await setToken(null);
          router.replace("/");
          return;
        }
        if (!retried && current) {
          // A race (the request left before the token was readable, or it changed meanwhile): try once more.
          return loadNight(true);
        }
        if (!current) {
          router.replace("/");
          return;
        }
        setError("Could not confirm your session. Pull down to try again.");
        return;
      }
      setError(err instanceof Error ? err.message : "Could not load your night.");
    }
  }, [router]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  return (
    <ScrollView style={styles.screen} refreshControl={<RefreshControl refreshing={false} onRefresh={() => load()} tintColor={colors.amber} />}>
      <Link href="/party" asChild>
        <Pressable style={styles.party}><Text style={styles.partyText}>Star Party</Text></Pressable>
      </Link>
      <Text style={styles.kicker}>YOUR BENCH</Text>
      <Text style={styles.title}>{me ? me.user.display_name : "Tonight"}</Text>
      {error ? <Text style={styles.error}>{error}</Text> : null}
      {me ? (
        <View style={styles.row}>
          <Stat label="Subs" value={String(me.stats.sub_count)} />
          <Stat label="Hours" value={(me.stats.exposure_s / 3600).toFixed(2)} />
          <Stat label="Fields" value={String(me.stats.target_count)} />
        </View>
      ) : null}
      <TonightSkyCard partyId={partyId} />
      <FramingLockCard framing={framing} />
      <Text style={styles.h2}>Master updates</Text>
      {notes.length === 0 ? <Text style={styles.muted}>When a shared master is rebuilt, it shows up here and as a notification.</Text> : notes.map((note) => (
        <Link key={note.id} href="/party" asChild>
          <Pressable style={styles.card}><Text style={styles.cardTitle}>{note.title}</Text><Text style={styles.muted}>{note.body}</Text></Pressable>
        </Link>
      ))}
      <Text style={styles.h2}>Recent subs</Text>
      {subs.length === 0 ? <Text style={styles.muted}>Nothing uploaded yet. Open Capture and {sentenceLabel(labelsFor(me?.user?.ecosystem_id).connect)}, or import a calibrated light (.fit, .fits, .xisf, or 16-bit .tif/.tiff).</Text> : subs.map((sub) => (
        <View key={sub.id} style={styles.card}>
          <Text style={styles.cardTitle}>{sub.filename}</Text>
          <Text style={styles.muted}>{sub.status}{sub.fwhm_arcsec ? ` · ${sub.fwhm_arcsec.toFixed(2)}″ FWHM` : ""}{sub.star_count != null ? ` · ${sub.star_count} stars` : ""}{sub.eccentricity ? ` · ecc ${sub.eccentricity.toFixed(2)}` : ""}</Text>
          {sub.reject_reason ? <Text style={styles.error}>{sub.reject_reason}</Text> : null}
        </View>
      ))}
      <Pressable onPress={() => router.push("/profile")}><Text style={styles.link}>Profile · rigs and {labelsFor(me?.user?.ecosystem_id).short}</Text></Pressable>
      <Pressable onPress={async () => { await signOut(); router.replace("/login"); }} testID="sign-out"><Text style={styles.link}>Sign Out</Text></Pressable>
    </ScrollView>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return <View style={styles.stat}><Text style={styles.statValue}>{value}</Text><Text style={styles.muted}>{label}</Text></View>;
}

const T = { canvas: "#07111B", surface: "#102330", teal: "#22D3D8", amber: "#FFB66E", live: "#EF4444", ink: "#F2F6FC", muted: "#A8B7CA" };

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: T.canvas, padding: 16 },
  kicker: { color: T.teal, letterSpacing: 1.2, fontSize: 12, fontFamily: font.b },
  title: { color: T.ink, fontSize: 32, fontFamily: font.sb, marginBottom: 8 },
  h2: { fontFamily: font.r, color: T.ink, fontSize: 18, marginTop: 18, marginBottom: 8 },
  muted: { fontFamily: font.r, color: T.muted },
  error: { fontFamily: font.r, color: colors.rose, marginVertical: 6 },
  row: { flexDirection: "row", gap: 10 },
  stat: { flex: 1, backgroundColor: T.surface, borderRadius: 16, padding: 12, borderWidth: 1, borderColor: T.teal },
  statValue: { color: T.ink, fontSize: 22, fontFamily: font.b },
  card: { backgroundColor: T.surface, borderRadius: 16, padding: 12, marginBottom: 8, borderWidth: 1, borderColor: T.teal },
  cardTitle: { color: T.ink, fontFamily: font.sb },
  link: { fontFamily: font.r, color: T.teal, marginVertical: 20 },
  party: { backgroundColor: T.amber, borderRadius: 26, paddingVertical: 16, alignItems: "center", marginBottom: 16, minHeight: 52, justifyContent: "center" },
  partyText: { color: T.canvas, fontFamily: font.xb, fontSize: 18 },
}));

export default withV5(Tonight, { art: "app" });
