import { useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Image, Pressable, Text, View } from "react-native";
import { themedSheet } from "../../src/themedStyles";
import { phone } from "../../src/phoneTokens";
import { useFocusEffect } from "expo-router";
import { api, ApiError, getToken, setToken } from "../../src/api";
import { needsOnboarding } from "../../src/onboarding";
import { signOut } from "../../src/session";
import { colors, font } from "../../src/theme";
import { withV5 } from "../../src/v5/withV5";
import { AppearanceToggle, useAppearance } from "../../src/Appearance";
import { getLibrary, listMyParties, partyTitle, type LibraryStack, type PartySummary } from "../../src/parties";
import { cardArt, cardArtKey } from "../../src/v5/art";
import { useAsiair } from "../../src/asiair/rn/controller";
import { useEcosystemLabels } from "../../src/useEcosystem";

type Forecast = {
  cloud: string;
  transparency: string;
  seeing: string;
  moon: string;
  bortle: string;
};

const EMPTY_FORECAST: Forecast = { cloud: "—", transparency: "—", seeing: "—", moon: "—", bortle: "—" };

function dash(value: unknown, suffix = ""): string {
  if (value == null || value === "") return "—";
  return `${value}${suffix}`;
}

function Tonight() {
  const router = useRouter();
  const { resolved } = useAppearance();
  const asiairState = useAsiair();
  const gear = useEcosystemLabels();
  const [me, setMe] = useState<any>(null);
  const [party, setParty] = useState<PartySummary | null>(null);
  const [stacks, setStacks] = useState<LibraryStack[]>([]);
  const [rig, setRig] = useState<any>(null);
  const [forecast, setForecast] = useState<Forecast>(EMPTY_FORECAST);
  const [error, setError] = useState("");
  const load = useCallback(async function loadNight(retried = false): Promise<void> {
    const token = await getToken();
    if (!token) {
      router.replace("/");
      return;
    }
    try {
      const profile = await api("/api/me");
      if (needsOnboarding(profile)) {
        router.replace("/onboarding");
        return;
      }
      setMe(profile);
      const [mine, library, rigs] = await Promise.all([
        listMyParties().catch(() => [] as PartySummary[]),
        getLibrary().catch(() => ({ stacks: [], masters: [], target_masters: [] })),
        api("/api/me/rigs").catch(() => ({ rigs: [] })),
      ]);
      const first = mine[0] || null;
      setParty(first);
      setStacks((library.stacks || []).slice(0, 4));
      const list = (rigs?.rigs || []) as any[];
      setRig(list.find((row) => row.is_default) || list[0] || null);
      if (first?.id) {
        try {
          const body = await api(`/api/parties/${first.id}/sky/forecast?nights=1`);
          const hour = (body.hours || [])[0] || {};
          setForecast({
            cloud: dash(hour.cloud_cover, "%"),
            transparency: dash(hour.transparency),
            seeing: dash(hour.seeing),
            moon: body.moon?.illumination != null ? `${Math.round(body.moon.illumination * 100)}%` : "—",
            bortle: dash(body.location?.bortle),
          });
        } catch {
          setForecast(EMPTY_FORECAST);
        }
      } else {
        setForecast(EMPTY_FORECAST);
      }
      setError("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        const current = await getToken();
        if (err.sentToken && current === err.sentToken) {
          await setToken(null);
          router.replace("/");
          return;
        }
        if (!retried && current) return loadNight(true);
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

  const hours = me ? `${(Number(me.stats?.exposure_s || 0) / 3600).toFixed(1)}h` : "—";
  const online = asiairState.phase === "connected";
  const heroArt = cardArt[cardArtKey(party?.target?.name, party?.name)];
  const metrics = [
    ["Cloud Cover", forecast.cloud],
    ["Transparency", forecast.transparency],
    ["Seeing", forecast.seeing],
    ["Moon", forecast.moon],
    ["Bortle", forecast.bortle],
  ] as const;

  return (
    <View style={styles.screen} testID="home-dashboard">
      <View style={styles.header}>
        <Text style={styles.title}>Tonight</Text>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <Pressable onPress={async () => { await signOut(); router.replace("/login"); }} testID="sign-out">
            <Text style={styles.muted}>Sign Out</Text>
          </Pressable>
          <AppearanceToggle compact />
        </View>
      </View>
      {error ? <Text style={styles.error}>{error}</Text> : null}

      <Pressable style={styles.hero} onPress={() => router.push({ pathname: "/sky-checker", params: party?.id ? { party: String(party.id) } : {} })} testID="tonights-sky">
        <Image source={heroArt} style={styles.heroArt} resizeMode="cover" />
        <View style={[styles.heroFade, resolved === "light" ? styles.heroFadeLight : styles.heroFadeDark]} />
        <View style={styles.metrics}>
          {metrics.map(([label, value]) => (
            <View key={label} style={styles.metric}>
              <Text style={styles.metricValue} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.75}>{value}</Text>
              <Text style={styles.metricLabel} numberOfLines={1}>{label}</Text>
            </View>
          ))}
        </View>
      </Pressable>

      <View style={styles.mid}>
        <View style={[styles.card, { flex: 0.52 }]} testID="your-bench">
          <Text style={styles.eyebrow}>Your Bench</Text>
          <Text style={styles.handle} numberOfLines={1}>{me?.user?.display_name || "—"}</Text>
          <View style={styles.kpis}>
            <Kpi label="Subs" value={me ? String(me.stats?.sub_count ?? 0) : "—"} />
            <Kpi label="Integration" value={hours} />
            <Kpi label="Targets" value={me ? String(me.stats?.target_count ?? 0) : "—"} />
          </View>
        </View>
        <View style={[styles.card, { flex: 0.48 }]} testID="rig-status">
          <View style={styles.cardHead}>
            <Text style={styles.cardTitle}>Rig Status</Text>
            <View style={styles.pill}>
              <View style={[styles.dot, { backgroundColor: online ? "#22C55E" : phone.muted }]} />
              <Text style={styles.pillText} numberOfLines={1}>{online ? `${gear.short} Online` : "Disconnected"}</Text>
            </View>
          </View>
          <View style={styles.tiles}>
            <Pressable style={styles.tile} onPress={() => router.push("/asiair")}>
              <Text style={styles.tileKind}>Camera</Text>
              <Text style={styles.tileName} numberOfLines={1}>{rig?.camera?.model || "Not set"}</Text>
              <Text style={styles.tileStatus} numberOfLines={1}>{rig?.camera?.model ? (online ? "Ready" : "Idle") : "Not set"}</Text>
            </Pressable>
            <Pressable style={styles.tile} onPress={() => router.push("/asiair")}>
              <Text style={styles.tileKind}>Mount</Text>
              <Text style={styles.tileName} numberOfLines={1}>{rig?.mount?.model || "Not set"}</Text>
              <Text style={styles.tileStatus} numberOfLines={1}>{rig?.mount?.model ? (online ? "Ready" : "Idle") : "Not set"}</Text>
            </Pressable>
          </View>
        </View>
      </View>

      <View style={styles.bottom}>
        <View style={[styles.card, { flex: 0.52 }]} testID="your-star-parties">
          <Text style={styles.cardTitle}>Your Star Parties</Text>
          {party ? (
            <Pressable style={styles.partyRow} onPress={() => router.push({ pathname: "/party/[id]", params: { id: String(party.id) } })}>
              <Image source={cardArt[cardArtKey(party.target?.name, partyTitle(party))]} style={styles.thumb} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={styles.partyName} numberOfLines={1}>{partyTitle(party)}</Text>
                <Text style={styles.muted} numberOfLines={1}>{party.member_count ?? 0} members · {((party.stack?.total_exposure || 0) / 3600).toFixed(1)} hrs</Text>
              </View>
              <View style={styles.join}><Text style={styles.joinText}>Join</Text></View>
            </Pressable>
          ) : (
            <View style={styles.emptyRow}>
              <Text style={styles.muted} numberOfLines={1}>No active parties yet.</Text>
              <Pressable style={styles.join} onPress={() => router.push("/party")}><Text style={styles.joinText}>Browse</Text></Pressable>
              <Pressable style={styles.host} onPress={() => router.push("/party")}><Text style={styles.hostText}>Host</Text></Pressable>
            </View>
          )}
        </View>
        <View style={[styles.card, { flex: 0.48 }]} testID="recent-masters">
          <Text style={styles.cardTitle}>Recent Masters</Text>
          {stacks.length ? (
            <View style={styles.masters}>
              {stacks.map((stack) => (
                <Pressable key={stack.stack_id} style={styles.master} onPress={() => router.push("/library")}>
                  <Image source={cardArt[cardArtKey(stack.target, stack.party_name)]} style={styles.masterArt} />
                  <Text style={styles.masterCap} numberOfLines={1}>{shortTarget(stack.target)}</Text>
                </Pressable>
              ))}
            </View>
          ) : (
            <Text style={styles.muted}>No masters yet.</Text>
          )}
        </View>
      </View>
    </View>
  );
}

function shortTarget(name: string | null | undefined): string {
  const text = String(name || "Stack");
  const match = text.match(/\b(M\s?\d+|NGC\s?\d+|IC\s?\d+)\b/i);
  return match ? match[1].replace(/\s+/g, "") : text.slice(0, 8);
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.kpi}>
      <Text style={styles.kpiValue} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.75}>{value}</Text>
      <Text style={styles.muted} numberOfLines={1}>{label}</Text>
    </View>
  );
}

const styles = themedSheet(() => ({
  screen: { flex: 1, minHeight: 0, backgroundColor: phone.canvas, paddingHorizontal: 0, paddingTop: 4, paddingBottom: 4, gap: 8 },
  header: { height: 32, flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 22, fontWeight: "700" },
  error: { color: colors.rose, fontFamily: font.r, fontSize: 12 },
  hero: { height: 110, borderRadius: 12, overflow: "hidden", backgroundColor: phone.surface, flexDirection: "row" },
  heroArt: { width: "45%", height: "100%" },
  heroFade: { position: "absolute", left: "28%", top: 0, bottom: 0, width: "22%" },
  heroFadeDark: { backgroundColor: "rgba(14,21,32,0.55)" },
  heroFadeLight: { backgroundColor: "rgba(245,247,250,0.55)" },
  metrics: { flex: 1, flexDirection: "row", alignItems: "center", paddingHorizontal: 8 },
  metric: { flex: 1, minWidth: 0, alignItems: "center", gap: 2 },
  metricValue: { color: phone.ink, fontFamily: font.b, fontSize: 14, fontVariant: ["tabular-nums"] },
  metricLabel: { color: phone.muted, fontFamily: font.m, fontSize: 10 },
  mid: { flexDirection: "row", gap: 8, height: 110 },
  bottom: { flexDirection: "row", gap: 8, height: 90 },
  card: { backgroundColor: phone.surface, borderRadius: 12, padding: 10, minWidth: 0, borderWidth: 1, borderColor: phone.line },
  eyebrow: { color: phone.muted, fontFamily: font.sb, fontSize: 11, letterSpacing: 0.4 },
  handle: { color: phone.ink, fontFamily: font.b, fontSize: 16, marginTop: 2 },
  kpis: { flexDirection: "row", marginTop: 8 },
  kpi: { flex: 1, minWidth: 0 },
  kpiValue: { color: phone.ink, fontFamily: font.b, fontSize: 16, fontVariant: ["tabular-nums"] },
  cardHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 6 },
  cardTitle: { color: phone.ink, fontFamily: font.b, fontSize: 13 },
  pill: { flexDirection: "row", alignItems: "center", gap: 4, backgroundColor: phone.selected, borderRadius: 10, paddingHorizontal: 6, height: 20 },
  pillText: { color: phone.ink, fontFamily: font.m, fontSize: 10 },
  dot: { width: 6, height: 6, borderRadius: 3 },
  tiles: { flexDirection: "row", gap: 6, marginTop: 8, flex: 1 },
  tile: { flex: 1, minWidth: 0, backgroundColor: phone.selected, borderRadius: 8, padding: 6 },
  tileKind: { color: phone.teal, fontFamily: font.sb, fontSize: 10 },
  tileName: { color: phone.ink, fontFamily: font.b, fontSize: 11, marginTop: 2 },
  tileStatus: { color: phone.muted, fontFamily: font.r, fontSize: 10, marginTop: 2 },
  partyRow: { flexDirection: "row", alignItems: "center", gap: 8, marginTop: 8 },
  thumb: { width: 40, height: 40, borderRadius: 8 },
  partyName: { color: phone.ink, fontFamily: font.b, fontSize: 12 },
  muted: { color: phone.muted, fontFamily: font.r, fontSize: 11 },
  join: { height: 24, paddingHorizontal: 10, borderRadius: 12, backgroundColor: "#f5b841", justifyContent: "center" },
  joinText: { color: "#1a1208", fontFamily: font.b, fontSize: 11 },
  emptyRow: { flexDirection: "row", alignItems: "center", gap: 6, marginTop: 10 },
  host: { height: 24, paddingHorizontal: 10, borderRadius: 12, borderWidth: 1, borderColor: phone.line, justifyContent: "center" },
  hostText: { color: phone.ink, fontFamily: font.sb, fontSize: 11 },
  masters: { flexDirection: "row", gap: 6, marginTop: 8 },
  master: { flex: 1, minWidth: 0, alignItems: "center" },
  masterArt: { width: 36, height: 36, borderRadius: 8 },
  masterCap: { color: phone.muted, fontFamily: font.m, fontSize: 10, marginTop: 2 },
}));

export default withV5(Tonight, { art: "app" });
