import { Link, useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { useFocusEffect } from "expo-router";
import { api, ApiError, getToken, setToken } from "../../src/api";
import { colors, font } from "../../src/theme";
import { TonightSkyCard } from "../../src/TonightSkyCard";
import { FramingLockCard } from "../../src/phase2/cards";
import { withV5 } from "../../src/v5/withV5";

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
      {subs.length === 0 ? <Text style={styles.muted}>Nothing uploaded yet. Open Capture and connect the ASIAIR, or import a calibrated FITS.</Text> : subs.map((sub) => (
        <View key={sub.id} style={styles.card}>
          <Text style={styles.cardTitle}>{sub.filename}</Text>
          <Text style={styles.muted}>{sub.status}{sub.fwhm_arcsec ? ` · ${sub.fwhm_arcsec.toFixed(2)}″ FWHM` : ""}{sub.star_count != null ? ` · ${sub.star_count} stars` : ""}{sub.eccentricity ? ` · ecc ${sub.eccentricity.toFixed(2)}` : ""}</Text>
          {sub.reject_reason ? <Text style={styles.error}>{sub.reject_reason}</Text> : null}
        </View>
      ))}
      <Pressable onPress={() => router.push("/profile")}><Text style={styles.link}>Profile · rigs and ASIAIR</Text></Pressable>
      <Pressable onPress={async () => {
        // The desktop window signs in by itself through the host, so sign-in is the host dashboard, not a login form.
        if ((globalThis as any)?.window?.__STARPARTY_DESKTOP__) { (globalThis as any).window.location.assign("/host/dashboard"); return; }
        await api("/api/auth/logout", { method: "POST" }).catch(() => {}); await setToken(null); router.replace("/");
      }}><Text style={styles.link}>{(globalThis as any)?.window?.__STARPARTY_DESKTOP__ ? "Back to host dashboard" : "Log out"}</Text></Pressable>
    </ScrollView>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return <View style={styles.stat}><Text style={styles.statValue}>{value}</Text><Text style={styles.muted}>{label}</Text></View>;
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "transparent", padding: 16 },
  kicker: { color: colors.amber, letterSpacing: 1.2, fontSize: 12, fontFamily: font.b },
  title: { color: colors.ink, fontSize: 32, fontFamily: font.sb, marginBottom: 8 },
  h2: { fontFamily: font.r, color: colors.ink, fontSize: 18, marginTop: 18, marginBottom: 8 },
  muted: { fontFamily: font.r, color: colors.muted },
  error: { fontFamily: font.r, color: colors.rose, marginVertical: 6 },
  row: { flexDirection: "row", gap: 10 },
  stat: { flex: 1, backgroundColor: colors.glass2, borderRadius: 16, padding: 12, borderWidth: 1, borderColor: colors.line },
  statValue: { color: colors.ink, fontSize: 22, fontFamily: font.b },
  card: { backgroundColor: colors.glass2, borderRadius: 16, padding: 12, marginBottom: 8, borderWidth: 1, borderColor: colors.line },
  cardTitle: { color: colors.ink, fontFamily: font.sb },
  link: { fontFamily: font.r, color: colors.teal, marginVertical: 20 },
  party: { backgroundColor: colors.amber, borderRadius: 26, paddingVertical: 16, alignItems: "center", marginBottom: 16 , minHeight: 52, justifyContent: "center", shadowColor: colors.pri, shadowOpacity: 0.3, shadowRadius: 10, shadowOffset: { width: 0, height: 6 }},
  partyText: { color: colors.amberInk, fontFamily: font.xb, fontSize: 18 },
});

export default withV5(Tonight, { art: "app" });
