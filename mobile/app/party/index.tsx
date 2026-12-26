// v5 Parties: my ACTIVE parties as 176 pt art cards, then every other open live party, a plain
// "No active parties" empty state, a Masters & Library row and a sticky Join dock.
// A phone can start Mobile Host (2-Person). Larger parties stay on the Windows/GPU host.
// Create: search Messier / NGC / IC / names, take the target read from your ASIAIR, or type RA / Dec; optional name;
// voting is optional ("Let everyone vote instead"). Radius / map discovery is Phase 2 and not shown.
import { Stack, useFocusEffect, useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { api, getToken } from "../../src/api";
import { HeaderAvatar } from "../../src/HeaderAvatar";
import { ReconnectChip } from "../../src/ReconnectBanner";
import { useAsiair } from "../../src/asiair/rn/controller";
import { HOST_MODE_MOBILE_2P, isDesktopHostShell, partyActions } from "../../src/hosting";
import { MobileHostGuide } from "../../src/MobileHostGuide";
import { StarboardParties } from "../../src/StarboardPartyList";
import { createParty, listJoinable, listMyParties, listOpenParties, rsvpParty, suggestTarget, type PartySummary, type TargetCard, type TargetPick } from "../../src/parties";
import { formatPartyTime } from "../../src/partyTime";
import { cleanName, defaultPartyName, NAME_MAX } from "../../src/partyName";
import { TargetSearch } from "../../src/TargetSearch";
import { PhonePartyCard } from "../../src/PhonePartyCard";
import { phone, phoneType } from "../../src/phoneTokens";
import { colors, font, type } from "../../src/theme";
import { NightModeToggle } from "../../src/NightMode";
import { ErrorRow, Field, GhostButton, GlassCard, Icon, Label, PrimaryButton, useScreenPadding } from "../../src/v5/ui";
import { HostReadinessBanner } from "../../src/HostReadinessBanner";
import { classifyHostReadiness, type HostReadiness } from "../../src/hostReadiness";

export default function PartyList() {
  if (isDesktopHostShell()) return <StarboardParties />;
  return <PhonePartyList />;
}

function PhonePartyList() {
  const router = useRouter();
  const { create: createRequested } = useLocalSearchParams<{ create?: string }>();
  const s = useAsiair();
  const pad = useScreenPadding({ top: true, bottom: false });
  const [parties, setParties] = useState<PartySummary[] | null>(null);
  const [history, setHistory] = useState<PartySummary[]>([]);
  const [openParties, setOpenParties] = useState<PartySummary[]>([]);
  const [signedIn, setSignedIn] = useState(true);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [suggestion, setSuggestion] = useState<TargetCard | null>(null);
  const [picked, setPicked] = useState<{ t: TargetPick; label: string } | null>(null);
  const [name, setName] = useState("");
  const [nameTouched, setNameTouched] = useState(false);
  const [readiness, setReadiness] = useState<HostReadiness | null>(null);
  const [filter, setFilter] = useState<"all" | "live" | "tonight" | "open">("all");
  const [query, setQuery] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);

  const load = useCallback(async () => {
    const token = await getToken();
    setSignedIn(!!token);
    try {
      if (!token) {
        setParties([]);
        setHistory([]);
        setOpenParties(await listOpenParties());
      } else {
        const [mine, joinable, past] = await Promise.all([
          listMyParties(),
          listJoinable().catch(() => [] as PartySummary[]),
          api("/api/parties?status=history").then((body) => (body.parties || []) as PartySummary[]).catch(() => [] as PartySummary[]),
        ]);
        setParties(mine);
        setOpenParties(joinable);
        setHistory(past);
      }
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load parties.");
    }
  }, []);
  useFocusEffect(useCallback(() => { void load(); const t = setInterval(load, 10000); return () => clearInterval(t); }, [load]));

  async function openCreate() {
    if (!signedIn) { router.push("/login"); return; }
    if (isDesktopHostShell()) { router.push("/party/create"); return; }
    setCreating(true);
    setPicked(null);
    setName("");
    setNameTouched(false);
    if (s.groups.length) suggestTarget(s.groups).then(setSuggestion).catch(() => {});
  }

  function open(p: PartySummary) {
    router.push(p.status === "voting" ? { pathname: "/party/vote", params: { id: String(p.id) } } : { pathname: "/party/[id]", params: { id: String(p.id) } });
  }

  async function create(target: { name?: string; ra?: number; dec?: number } | null, voting = false) {
    setBusy(true);
    setError("");
    try {
      const p = await createParty(target, voting, voting ? undefined : cleanName(name) || undefined, { host_mode: HOST_MODE_MOBILE_2P });
      setCreating(false);
      open(p);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the party.");
    } finally {
      setBusy(false);
    }
  }

  const desktopHost = isDesktopHostShell();
  const actions = partyActions(desktopHost);
  useEffect(() => {
    if (!desktopHost || !signedIn) { setReadiness(null); return; }
    api("/api/host/stacking").then((body) => {
      setReadiness(body?.applicable ? classifyHostReadiness(body) : null);
    }).catch(() => setReadiness(null));
  }, [desktopHost, signedIn]);
  useEffect(() => {
    if (desktopHost && createRequested === "1") {
      router.setParams({ create: "" });
      void openCreate();
    }
  }, [createRequested, desktopHost]);
  const empty = parties !== null && !parties.length && !openParties.length && !history.length;
  return (
    <View style={[styles.screen, { minHeight: 0 }]} testID="parties">
      <Stack.Screen options={{ headerShown: false }} />
      <ScrollView
        style={{ flex: 1, minHeight: 0 }}
        contentContainerStyle={[pad, { paddingTop: 12, paddingBottom: 24 }, styles.column]}
        keyboardShouldPersistTaps="handled"
        refreshControl={<RefreshControl refreshing={refreshing} tintColor={colors.ink2} onRefresh={async () => { setRefreshing(true); await load(); setRefreshing(false); }} />}
      >
        {desktopHost ? <HostReadinessBanner readiness={readiness} /> : null}

        {creating && actions.includes("create") ? (
          <GlassCard testID="create-panel" style={{ gap: 4 }}>
            <Text style={styles.h2}>Mobile Host (2-Person)</Text>
            <Text style={styles.sub}>Pick the target you and one friend will shoot. No Windows PC required.</Text>
            <MobileHostGuide />
            {picked ? (
              <>
                <View style={styles.picked} testID="picked-target">
                  <Icon name="target" size={18} color={colors.acc} />
                  <Text style={styles.pickedText} numberOfLines={1}>{picked.label}</Text>
                  <Pressable onPress={() => setPicked(null)} hitSlop={8}><Text style={styles.link}>Change</Text></Pressable>
                </View>
                <Field label="Party name (optional)" value={name} maxLength={NAME_MAX} testID="party-name-input" accessibilityLabel="Party name"
                  onChangeText={(v) => { setNameTouched(true); setName(v); }} placeholder="Give your party a name" />
                <PrimaryButton title={busy ? "Starting…" : "Start party"} onPress={() => create(picked.t)} busy={busy} testID="create-submit" />
              </>
            ) : (
              <TargetSearch suggestion={suggestion} busy={busy} cta="Use this target"
                onPick={(t, label) => { setPicked({ t, label }); if (!nameTouched) setName(defaultPartyName(label)); }} />
            )}
            <GhostButton title="Let everyone vote instead" onPress={() => create(null, true)} disabled={busy} testID="create-vote" style={{ marginTop: 10 }} />
            <Pressable onPress={() => setCreating(false)} style={{ alignItems: "center", paddingVertical: 10 }}><Text style={styles.link}>Cancel</Text></Pressable>
          </GlassCard>
        ) : null}

        <View style={styles.heroWash} pointerEvents="none" />
        <View style={styles.titleRow}>
          <Text style={styles.heading} accessibilityRole="header">Parties</Text>
          <View style={styles.titleActions}>
            <Pressable style={styles.searchCircle} onPress={() => setSearchOpen((v) => !v)} accessibilityRole="button" accessibilityLabel="Search parties" testID="parties-search">
              <Icon name="target" size={16} color={phone.ink} />
            </Pressable>
            {actions.includes("create") ? (
              <Pressable style={styles.hostPill} onPress={openCreate} accessibilityRole="button" testID="create-party">
                <Text style={styles.hostPillText}>+ Host</Text>
              </Pressable>
            ) : null}
          </View>
        </View>
        {searchOpen ? (
          <TextInput
            value={query}
            onChangeText={setQuery}
            placeholder="Search parties"
            placeholderTextColor={phone.muted}
            style={styles.searchField}
            testID="parties-search-field"
          />
        ) : null}
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips}>
          {([["all", "All"], ["live", "Live Now"], ["tonight", "Tonight"], ["open", "Open Rigs"]] as const).map(([key, label]) => (
            <Pressable key={key} onPress={() => setFilter(key)} style={[styles.chip, filter === key && styles.chipOn]} accessibilityRole="button" accessibilityState={{ selected: filter === key }}>
              <Text style={[styles.chipText, filter === key && styles.chipTextOn]}>{label}</Text>
            </Pressable>
          ))}
        </ScrollView>
        <View style={styles.headActions}>
          <Pressable style={styles.discover} onPress={() => router.push("/party/join")} testID="discover-join" accessibilityRole="button">
            <Text style={styles.discoverText}>Discover & Join</Text>
          </Pressable>
        </View>

        {error ? <ErrorRow text={error} /> : null}
        {parties === null && !error ? <Text style={styles.sub}>Loading parties…</Text> : null}

        {(() => {
          const q = query.trim().toLowerCase();
          const match = (p: PartySummary) => !q || `${p.name || ""} ${p.target?.name || ""}`.toLowerCase().includes(q);
          const mine = (parties || []).filter(match);
          const openList = openParties.filter(match);
          const liveMine = mine.filter((p) => p.status === "live" || p.status === "voting");
          const liveOpen = openList.filter((p) => p.status === "live" || p.status === "voting");
          const featured = liveMine[0] || liveOpen[0] || mine[0] || openList[0] || null;
          let liveNow = [...liveMine, ...liveOpen.filter((p) => !liveMine.some((m) => m.id === p.id))].filter((p) => p.id !== featured?.id);
          let upcoming = [...mine, ...openList].filter((p) => p.id !== featured?.id && !liveNow.some((l) => l.id === p.id));
          if (filter === "live") { upcoming = []; }
          if (filter === "tonight") { liveNow = []; }
          if (filter === "open") { liveNow = liveNow.filter((p) => (p.member_count ?? p.members?.length ?? 0) < (p.max_members ?? 99)); }
          const rsvp = (p: PartySummary) => { void rsvpParty(p.id).then(() => load()).catch((err) => setError(err instanceof Error ? err.message : "Could not RSVP.")); };
          return (
            <>
              {featured && filter !== "tonight" ? (
                <PhonePartyCard
                  party={featured}
                  mine={!!featured.is_member || !!featured.is_host}
                  variant="featured"
                  onPrimary={() => open(featured)}
                  onView={() => open(featured)}
                  onRsvp={() => rsvp(featured)}
                  testID={featured.is_member || featured.is_host ? `party-${featured.id}` : `open-party-${featured.id}`}
                />
              ) : null}
              {mine.filter((p) => p.id !== featured?.id).some((p) => p.is_host || p.my_role === "co-host") ? mine.filter((p) => p.id !== featured?.id && (p.is_host || p.my_role === "co-host")).map((p) => (
                <Pressable key={`set-${p.id}`} testID="party-switcher" onPress={() => router.push({ pathname: "/party/settings", params: { id: String(p.id) } })} style={{ alignSelf: "flex-end", minHeight: 32, justifyContent: "center" }}>
                  <Text style={styles.link}>Party settings</Text>
                </Pressable>
              )) : null}
              {liveNow.length || (filter !== "tonight" && (liveMine.length || liveOpen.length)) ? (
                <View testID="open-parties-section">
                  <Text style={styles.section}>Live Now</Text>
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.shelf}>
                    {(liveNow.length ? liveNow : []).map((p) => (
                      <PhonePartyCard
                        key={p.id}
                        party={p}
                        mine={!!p.is_member}
                        variant="album"
                        onPrimary={() => open(p)}
                        onView={() => open(p)}
                        onRsvp={() => rsvp(p)}
                        testID={`open-party-${p.id}`}
                      />
                    ))}
                  </ScrollView>
                </View>
              ) : openParties.length && !liveNow.length && featured && openParties.every((p) => p.id === featured.id) ? (
                <View testID="open-parties-section" />
              ) : null}
              {upcoming.length ? (
                <View>
                  <Text style={styles.section}>Starting Tonight</Text>
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.shelf}>
                    {upcoming.map((p) => (
                      <PhonePartyCard
                        key={p.id}
                        party={p}
                        mine={!!p.is_member}
                        variant="album"
                        onPrimary={() => open(p)}
                        onView={() => open(p)}
                        onRsvp={() => rsvp(p)}
                        testID={p.is_member ? `party-${p.id}` : `open-party-${p.id}`}
                      />
                    ))}
                  </ScrollView>
                </View>
              ) : null}
            </>
          );
        })()}

        {history.length ? (
          <View testID="party-history">
            <Label>HISTORY</Label>
            {history.map((p) => (
              <Pressable key={p.id} onPress={() => open(p)} testID={`history-${p.id}`} style={styles.history} accessibilityRole="button">
                <Text style={styles.historyTitle} numberOfLines={1}>{p.name || p.target?.name || `Party ${p.id}`}</Text>
                <Text style={styles.closedBadge}>Closed</Text>
                <Text style={styles.sub}>{p.closed_at ? formatPartyTime(p.closed_at) : "Closed"}{p.close_reason === "inactivity" ? " · closed for inactivity" : ""}</Text>
              </Pressable>
            ))}
          </View>
        ) : null}

        {empty ? (
          <View style={styles.empty} testID="parties-empty">
            <Icon name="star" size={40} color={colors.ink3} />
            <Text style={styles.section}>No active parties</Text>
            <Text style={styles.sub}>{actions.includes("create") ? "Create a 2-person mobile party, or join one." : "Join a party. Parties are started on the computer."}</Text>
          </View>
        ) : null}

        {!signedIn ? (
          <GlassCard style={{ marginTop: 8, gap: 10 }}>
            <Text style={styles.sub}>Sign in to join a party, chat and upload from your ASIAIR.</Text>
            <PrimaryButton title="Sign in" height={32} onPress={() => router.push("/login")} testID="parties-signin" />
          </GlassCard>
        ) : null}
      </ScrollView>

      <View style={[styles.dock, { flexShrink: 0, paddingBottom: 12, paddingLeft: pad.paddingLeft, paddingRight: pad.paddingRight }]}>
        <Pressable style={styles.libRow} onPress={() => router.push("/library")} testID="open-library" accessibilityRole="button" accessibilityLabel="Library: saved masters and finished stacks">
          <Icon name="layers" size={18} color={phone.teal} />
          <Text style={styles.libText}>Masters & Library</Text>
          <Icon name="chev" size={16} color={phone.muted} />
        </Pressable>
        {!creating ? (
          <View style={[styles.dockRow, styles.column]}>
            {actions.includes("create") ? (
              <PrimaryButton title="Mobile Host (2-Person)" height={32} onPress={openCreate} style={{ flex: 1.4 }} testID="create-party-dock" />
            ) : null}
            <Pressable style={styles.joinBtn} onPress={() => router.push("/party/join")} testID="join-party" accessibilityRole="button">
              <Text style={styles.joinText}>Join</Text>
            </Pressable>
          </View>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, height: "100%", minHeight: 0, backgroundColor: phone.canvas },
  column: { width: "100%", maxWidth: 720, alignSelf: "center" },
  heading: { color: phone.ink, fontFamily: font.b, fontSize: 28, lineHeight: 34, fontWeight: "700", marginBottom: 4 },
  section: { color: phone.section, fontFamily: font.sb, fontSize: 11, fontWeight: "600", letterSpacing: 0.6, textTransform: "uppercase", marginTop: 16, marginBottom: 10 },
  titleRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginBottom: 10 },
  titleActions: { flexDirection: "row", alignItems: "center", gap: 8 },
  searchCircle: { width: 34, height: 34, borderRadius: 17, backgroundColor: "rgba(255,255,255,0.08)", alignItems: "center", justifyContent: "center" },
  hostPill: { height: 30, borderRadius: 15, paddingHorizontal: 12, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center" },
  hostPillText: { color: phone.amberInk, fontFamily: font.b, fontSize: 13 },
  searchField: { height: 40, borderRadius: 12, backgroundColor: "rgba(255,255,255,0.06)", color: phone.ink, paddingHorizontal: 12, marginBottom: 10 },
  chips: { gap: 8, paddingBottom: 8 },
  chip: { height: 30, borderRadius: 15, paddingHorizontal: 12, backgroundColor: "rgba(255,255,255,0.08)", alignItems: "center", justifyContent: "center" },
  chipOn: { backgroundColor: "#FFFFFF" },
  chipText: { color: phone.ink, fontFamily: font.sb, fontSize: 13 },
  chipTextOn: { color: "#101216" },
  shelf: { paddingRight: 20, paddingBottom: 8 },
  h2: { ...type.h2, color: phone.ink },
  sub: { color: phone.body, ...phoneType.body, fontFamily: font.r },
  link: { color: phone.teal, fontSize: 14, fontFamily: font.sb },
  headActions: { flexDirection: "row", marginTop: 10, marginBottom: 8 },
  discover: { height: 30, paddingHorizontal: 14, borderRadius: 15, backgroundColor: "rgba(255,255,255,0.08)", alignItems: "center", justifyContent: "center" },
  discoverText: { color: phone.ink, fontFamily: font.sb, fontSize: 13 },
  picked: { flexDirection: "row", alignItems: "center", gap: 10, height: 48, borderRadius: 12, backgroundColor: colors.accBg, paddingHorizontal: 14, marginVertical: 10 },
  pickedText: { color: colors.ink, fontSize: 16, fontFamily: font.sb, flex: 1 },
  empty: { alignItems: "center", gap: 8, paddingVertical: 48 },
  dock: { backgroundColor: phone.frost, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: phone.hair, paddingTop: 10, gap: 10 },
  dockRow: { flexDirection: "row", gap: 10 },
  libRow: { minHeight: 44, flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 4, width: "100%", maxWidth: 720, alignSelf: "center", borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: phone.hair },
  libText: { color: phone.ink, fontSize: 16, fontFamily: font.sb, flex: 1 },
  joinBtn: { flex: 1, height: 32, borderRadius: 16, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center" },
  joinText: { color: phone.amberInk, fontFamily: font.b, fontSize: 14 },
  history: { paddingVertical: 12, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: phone.hair },
  historyTitle: { color: phone.ink, fontFamily: font.sb, fontSize: 16 },
  closedBadge: { color: phone.muted, fontFamily: font.b, fontSize: 12, letterSpacing: 0.6, marginTop: 4 },
  heroWash: { position: "absolute", top: 0, left: 0, right: 0, height: 220, backgroundColor: "rgba(98,214,190,0.08)" },
  grid: { flexDirection: "row", flexWrap: "wrap", justifyContent: "space-between" },
  gridItem: { width: "48%" },
});
