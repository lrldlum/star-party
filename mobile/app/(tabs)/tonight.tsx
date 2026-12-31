import { useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Image, Modal, Pressable, ScrollView, Text, View } from "react-native";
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
import { loadLiveForecast, type LiveForecast } from "../../src/skyForecast";
import { ObservingLocationPanel } from "../../src/ObservingLocationPanel";
import { displayLocationLabel, hydrateLocalLocation, savedObservingLocation } from "../../src/observingLocation";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "../../src/modalOrientations";
import { ProceduralSkyCanvas } from "../../src/ProceduralSkyCanvas";
import { BortleIcon, CloudCoverIcon, MoonPhaseIcon, SeeingIcon, TransparencyIcon } from "../../src/ConditionTileIcon";
import {
  bortleColor,
  cloudIconKind,
  parsePercent,
  qualityColor,
  seeingTier,
  transparencyTier,
} from "../../src/skyTileConfig";
import { MOON_PHASE_LABEL } from "../../src/skyForecastMath";
import { countLabel, hoursLabel } from "../../src/countLabel";

const EMPTY_FORECAST: LiveForecast = {
  cloud: "—", transparency: "—", seeing: "—", moon: "—", bortle: "—",
  locationLabel: "Location needed", source: "none",
  cloudPct: null, moonPct: 0, moonCycle: 0, moonPhase: "new", bortleNum: null,
};

function Tonight() {
  const router = useRouter();
  const { resolved } = useAppearance();
  const asiairState = useAsiair();
  const gear = useEcosystemLabels();
  const [me, setMe] = useState<any>(null);
  const [party, setParty] = useState<PartySummary | null>(null);
  const [stacks, setStacks] = useState<LibraryStack[]>([]);
  const [rig, setRig] = useState<any>(null);
  const [forecast, setForecast] = useState<LiveForecast>(EMPTY_FORECAST);
  const [locationOpen, setLocationOpen] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(async function loadNight(retried = false, alive: () => boolean = () => true): Promise<void> {
    const token = await getToken();
    if (!alive()) return;
    if (!token) {
      router.replace("/");
      return;
    }
    try {
      const profile = await api("/api/me");
      if (!alive()) return;
      if (needsOnboarding(profile)) {
        router.replace("/onboarding");
        return;
      }
      setMe(profile);
      await hydrateLocalLocation();
      if (!alive()) return;
      const [mine, library, rigs] = await Promise.all([
        listMyParties().catch(() => [] as PartySummary[]),
        getLibrary().catch(() => ({ stacks: [], masters: [], target_masters: [] })),
        api("/api/me/rigs").catch(() => ({ rigs: [] })),
      ]);
      if (!alive()) return;
      const first = mine[0] || null;
      setParty(first);
      setStacks((library.stacks || []).slice(0, 4));
      const list = (rigs?.rigs || []) as any[];
      setRig(list.find((row) => row.is_default) || list[0] || null);
      const live: LiveForecast = await loadLiveForecast({ user: profile.user });
      if (!alive()) return;
      setForecast(live);
      setError("");
    } catch (err) {
      if (!alive()) return;
      if (err instanceof ApiError && err.status === 401) {
        const current = await getToken();
        if (!alive()) return;
        if (err.sentToken && current === err.sentToken) {
          await setToken(null);
          router.replace("/");
          return;
        }
        if (!retried && current) return loadNight(true, alive);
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
  useFocusEffect(useCallback(() => {
    let live = true;
    void load(false, () => live);
    return () => { live = false; };
  }, [load]));

  const hours = me ? `${(Number(me.stats?.exposure_s || 0) / 3600).toFixed(1)}h` : "—";
  const online = asiairState.phase === "connected";
  const transColor = qualityColor(transparencyTier(forecast.transparency));
  const seeingColor = qualityColor(seeingTier(forecast.seeing));
  const bortleTint = bortleColor(forecast.bortleNum ?? parsePercent(forecast.bortle));
  const cloudKind = cloudIconKind(forecast.cloudPct ?? parsePercent(forecast.cloud));
  const metrics = [
    { label: "Cloud Cover", value: forecast.cloud, color: phone.ink, icon: <CloudCoverIcon kind={cloudKind} color={phone.ink} /> },
    { label: "Transparency", value: forecast.transparency, color: transColor, icon: <TransparencyIcon color={transColor} /> },
    { label: "Seeing", value: forecast.seeing, color: seeingColor, icon: <SeeingIcon color={seeingColor} /> },
    { label: "Moon", value: forecast.moon, color: phone.ink, icon: <MoonPhaseIcon phase={forecast.moonPhase} color={phone.ink} />, hint: MOON_PHASE_LABEL[forecast.moonPhase] },
    { label: "Bortle", value: forecast.bortle, color: bortleTint, icon: <BortleIcon color={bortleTint} /> },
  ];

  return (
    <View style={styles.screen} testID="home-dashboard">
    <ScrollView style={{ flex: 1 }} contentContainerStyle={styles.screenContent}>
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
        <View style={styles.heroArt}>
          <ProceduralSkyCanvas
            bortle={forecast.bortleNum}
            cloud={forecast.cloudPct}
            moonPhase={forecast.moonPhase}
            moonPct={forecast.moonPct}
            moonCycle={forecast.moonCycle}
            light={resolved === "light"}
          />
        </View>
        <View style={styles.metrics}>
          {metrics.map((item) => (
            <View key={item.label} style={styles.metric} testID={`forecast-${item.label.toLowerCase().replace(/\s+/g, "-")}`}>
              {item.icon}
              <Text style={[styles.metricValue, { color: item.color }]} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.75}>{item.value}</Text>
              <Text style={styles.metricLabel} numberOfLines={1}>{item.hint || item.label}</Text>
            </View>
          ))}
        </View>
      </Pressable>

      <View style={styles.mid}>
        <Pressable style={[styles.card, { flex: 0.52 }]} onPress={() => setLocationOpen(true)} testID="your-bench">
          <View style={styles.cardHead}>
            <Text style={styles.eyebrow}>Your Bench</Text>
            <Pressable style={styles.locChip} onPress={() => setLocationOpen(true)} testID="bench-location">
              <Text style={styles.locChipText} numberOfLines={1}>{displayLocationLabel(me?.user)}</Text>
            </Pressable>
          </View>
          <Text style={styles.handle} numberOfLines={1}>{me?.user?.display_name || "Your Bench"}</Text>
          <View style={styles.kpis}>
            <Kpi label="Subs" value={me ? String(me.stats?.sub_count ?? 0) : "—"} />
            <Kpi label="Integration" value={hours} />
            <Kpi label="Targets" value={me ? String(me.stats?.target_count ?? 0) : "—"} />
          </View>
        </Pressable>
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
                <Text style={styles.muted} numberOfLines={1}>{countLabel(party.member_count ?? 0, "member")} · {hoursLabel((party.stack?.total_exposure || 0) / 3600)}</Text>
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
      <View style={styles.logoRow} testID="home-logo">
        <Image source={require("../../assets/icon.png")} style={styles.logo} />
        <Text style={styles.logoText}>Star Party</Text>
      </View>
    </ScrollView>
      <Modal visible={locationOpen} transparent animationType="fade" onRequestClose={() => setLocationOpen(false)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <Pressable style={styles.scrim} onPress={() => setLocationOpen(false)}>
          <Pressable style={styles.sheet} onPress={() => {}}>
            <ObservingLocationPanel
              initial={savedObservingLocation(me?.user)}
              onSaved={() => { setLocationOpen(false); void load(); }}
            />
          </Pressable>
        </Pressable>
      </Modal>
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
  screen: { flex: 1, minHeight: 0, backgroundColor: phone.canvas },
  screenContent: { paddingHorizontal: 0, paddingTop: 4, paddingBottom: 8, gap: 8 },
  header: { height: 32, flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 22, fontWeight: "700" },
  error: { color: colors.rose, fontFamily: font.r, fontSize: 12 },
  hero: { borderRadius: 12, overflow: "hidden", backgroundColor: phone.surface },
  heroArt: { width: "100%", height: 220, overflow: "hidden" },
  logoRow: { flexDirection: "row", alignItems: "center", gap: 6, height: 28, paddingLeft: 2 },
  logo: { width: 22, height: 22, borderRadius: 6 },
  logoText: { color: phone.muted, fontFamily: font.sb, fontSize: 11 },
  metrics: { flexDirection: "row", alignItems: "center", paddingHorizontal: 8, paddingVertical: 8, backgroundColor: phone.surface },
  metric: { flex: 1, minWidth: 0, alignItems: "center", gap: 1 },
  metricIcon: { color: phone.teal, fontSize: 12, lineHeight: 14 },
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", padding: 24 },
  sheet: { maxWidth: 520, width: "100%", alignSelf: "center" },
  metricValue: { color: phone.ink, fontFamily: font.b, fontSize: 14, fontVariant: ["tabular-nums"] },
  metricLabel: { color: phone.muted, fontFamily: font.m, fontSize: 10 },
  mid: { flexDirection: "row", gap: 8, minHeight: 118 },
  bottom: { flexDirection: "row", gap: 8, minHeight: 86 },
  card: { backgroundColor: phone.surface, borderRadius: 12, padding: 10, minWidth: 0, borderWidth: 1, borderColor: phone.line, overflow: "visible" },
  eyebrow: { color: phone.muted, fontFamily: font.sb, fontSize: 11, letterSpacing: 0.4, lineHeight: 14 },
  handle: { color: phone.ink, fontFamily: font.b, fontSize: 16, lineHeight: 22, marginTop: 4 },
  kpis: { flexDirection: "row", marginTop: 8 },
  kpi: { flex: 1, minWidth: 0 },
  kpiValue: { color: phone.ink, fontFamily: font.b, fontSize: 16, lineHeight: 20, fontVariant: ["tabular-nums"] },
  cardHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 6 },
  locChip: { maxWidth: "62%", minHeight: 20, paddingHorizontal: 6, paddingVertical: 2, borderRadius: 9, backgroundColor: phone.selected, justifyContent: "center" },
  locChipText: { color: phone.teal, fontFamily: font.sb, fontSize: 10, lineHeight: 13 },
  cardTitle: { color: phone.ink, fontFamily: font.b, fontSize: 13, lineHeight: 18 },
  pill: { flexDirection: "row", alignItems: "center", gap: 4, backgroundColor: phone.selected, borderRadius: 10, paddingHorizontal: 6, minHeight: 20 },
  pillText: { color: phone.ink, fontFamily: font.m, fontSize: 10, lineHeight: 13 },
  dot: { width: 6, height: 6, borderRadius: 3 },
  tiles: { flexDirection: "row", gap: 6, marginTop: 8 },
  tile: { flex: 1, minWidth: 0, backgroundColor: phone.selected, borderRadius: 8, paddingHorizontal: 6, paddingVertical: 7 },
  tileKind: { color: phone.teal, fontFamily: font.sb, fontSize: 10, lineHeight: 13 },
  tileName: { color: phone.ink, fontFamily: font.b, fontSize: 11, lineHeight: 15, marginTop: 2 },
  tileStatus: { color: phone.muted, fontFamily: font.r, fontSize: 10, lineHeight: 14, marginTop: 2 },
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
