// v5 Parties: my ACTIVE parties as 176 pt art cards, then every other open live party, a plain
// "No active parties" empty state, a Masters & Library row and a sticky Join dock.
// A phone can start Mobile Host (2-Person). Larger parties stay on the Windows/GPU host.
// Create: search Messier / NGC / IC / names, take the target read from your ASIAIR, or type RA / Dec; optional name;
// voting is optional ("Let everyone vote instead"). Radius / map discovery is Phase 2 and not shown.
import { Stack, useFocusEffect, useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Modal, PanResponder, Pressable, RefreshControl, ScrollView, StyleSheet, Text, TextInput, View, useWindowDimensions } from "react-native";
import { useRef } from "react";
import { api, getToken } from "../../src/api";
import { HeaderAvatar } from "../../src/HeaderAvatar";
import { ReconnectChip } from "../../src/ReconnectBanner";
import { useAsiair } from "../../src/asiair/rn/controller";
import { HOST_MODE_MOBILE_2P, isDesktopHostShell, partyActions } from "../../src/hosting";
import { MobileHostGuide } from "../../src/MobileHostGuide";
import { StarboardParties } from "../../src/StarboardPartyList";
import { createParty, deleteParty, listJoinable, listMyParties, listOpenParties, rsvpParty, suggestTarget, type PartySummary, type TargetCard, type TargetPick } from "../../src/parties";
import { downloadCountdownLabel, partyHasImagingData } from "../../src/partyExpiry";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "../../src/modalOrientations";
import { cleanName, defaultPartyName, NAME_MAX } from "../../src/partyName";
import { TargetSearch } from "../../src/TargetSearch";
import { PhoneBrowseHero, PhonePartyCard } from "../../src/PhonePartyCard";
import { AppearanceToggle, useAppearance } from "../../src/Appearance";
import { featuredBrowseParty, groupBrowseParties } from "../../src/browseParties";
import { partyTitle } from "../../src/parties";
import { phone, phoneType } from "../../src/phoneTokens";
import { useNightMode } from "../../src/NightMode";
import { colors, font, type } from "../../src/theme";
import { ErrorRow, Field, GhostButton, GlassCard, Icon, PrimaryButton, useScreenPadding } from "../../src/v5/ui";
import { HostReadinessBanner } from "../../src/HostReadinessBanner";
import { classifyHostReadiness, type HostReadiness } from "../../src/hostReadiness";
import { themedSheet } from "../../src/themedStyles";
import { TabErrorBoundary } from "../../src/TabErrorBoundary";

function SwipeDeleteRow({ enabled, onDelete, deleteTestID, children }: { enabled: boolean; onDelete: () => void; deleteTestID?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const pan = useRef(
    PanResponder.create({
      onMoveShouldSetPanResponder: (_e, g) => enabled && Math.abs(g.dx) > 12 && Math.abs(g.dx) > Math.abs(g.dy),
      onPanResponderRelease: (_e, g) => {
        if (!enabled) return;
        if (g.dx < -40) setOpen(true);
        if (g.dx > 24) setOpen(false);
      },
    }),
  ).current;
  if (!enabled) return <View>{children}</View>;
  return (
    <View style={{ overflow: "hidden", borderRadius: 10 }} {...pan.panHandlers}>
      {open ? (
        <Pressable
          onPress={() => { setOpen(false); onDelete(); }}
          testID={deleteTestID}
          accessibilityRole="button"
          accessibilityLabel="Delete"
          style={{ position: "absolute", right: 0, top: 0, bottom: 0, width: 84, backgroundColor: "#DC2626", alignItems: "center", justifyContent: "center" }}
        >
          <Text style={{ color: "#FFFFFF", fontFamily: font.b, fontSize: 13 }}>Delete</Text>
        </Pressable>
      ) : null}
      <View style={{ transform: [{ translateX: open ? -84 : 0 }], backgroundColor: phone.canvas }}>{children}</View>
    </View>
  );
}

export default function PartyList() {
  if (isDesktopHostShell()) return <StarboardParties />;
  return <TabErrorBoundary name="Parties"><PhonePartyList /></TabErrorBoundary>;
}

function PhonePartyList() {
  const router = useRouter();
  const { create: createRequested } = useLocalSearchParams<{ create?: string }>();
  const s = useAsiair();
  const pad = useScreenPadding({ bottom: false });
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

  const load = useCallback(async (alive: () => boolean = () => true) => {
    const token = await getToken();
    if (!alive()) return;
    setSignedIn(!!token);
    try {
      if (!token) {
        setParties([]);
        setHistory([]);
        const open = await listOpenParties();
        if (!alive()) return;
        setOpenParties(open);
      } else {
        const [mine, joinable, past] = await Promise.all([
          listMyParties(),
          listJoinable().catch(() => [] as PartySummary[]),
          api("/api/parties?status=history").then((body) => (body.parties || []) as PartySummary[]).catch(() => [] as PartySummary[]),
        ]);
        if (!alive()) return;
        setParties(mine);
        setOpenParties(joinable);
        setHistory(past);
      }
      setError("");
    } catch (err) {
      if (!alive()) return;
      setError(err instanceof Error ? err.message : "Could not load parties.");
    }
  }, []);
  useFocusEffect(useCallback(() => {
    let live = true;
    const alive = () => live;
    void load(alive);
    const t = setInterval(() => { void load(alive); }, 10000);
    return () => { live = false; clearInterval(t); };
  }, [load]));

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
  const { night } = useNightMode();
  const { resolved } = useAppearance();
  const light = !night && resolved === "light";
  const { width } = useWindowDimensions();
  const cols = width >= 1100 ? 5 : width >= 860 ? 4 : width >= 640 ? 3 : 2;
  const groupedOpen = groupBrowseParties(openParties);
  const groupedMine = groupBrowseParties(parties || []);
  const featured = featuredBrowseParty([...(parties || []), ...openParties]);
  const mineLive = groupedMine.live.filter((party) => party.id !== featured?.id);
  const openLive = groupedOpen.live.filter((party) => party.id !== featured?.id);
  const canvas = resolved === "light" ? phone.canvas : phone.canvas;
  const [pendingDelete, setPendingDelete] = useState<PartySummary | null>(null);
  const [browseFilter, setBrowseFilter] = useState<"all" | "live" | "tonight" | "rigs">("all");
  const [browseQuery, setBrowseQuery] = useState("");
  const shelf = [...(parties || []), ...openParties].filter((party, index, all) => all.findIndex((row) => row.id === party.id) === index).filter((party) => {
    const hay = `${partyTitle(party)} ${party.target?.name || ""}`.toLowerCase();
    if (browseQuery && !hay.includes(browseQuery.toLowerCase())) return false;
    if (browseFilter === "live") return party.status === "live";
    if (browseFilter === "tonight") return true;
    if (browseFilter === "rigs") return (party.member_count || 0) < 8;
    return true;
  });
  return (
    <View style={[styles.screen, { minHeight: 0, backgroundColor: canvas }]} testID="parties">
      <View style={{ height: 40, flexDirection: "row", alignItems: "center", paddingHorizontal: 10, gap: 6, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: phone.line }} testID="parties-topbar">
        {([["all", "All"], ["live", "Live Now"], ["tonight", "Tonight"], ["rigs", "Open Rigs"]] as const).map(([id, label]) => (
          <Pressable key={id} onPress={() => setBrowseFilter(id)} style={{ height: 26, paddingHorizontal: 8, borderRadius: 13, backgroundColor: browseFilter === id ? phone.teal : phone.selected, justifyContent: "center" }}>
            <Text style={{ color: browseFilter === id ? "#FFFFFF" : phone.ink, fontFamily: font.sb, fontSize: 11 }}>{label}</Text>
          </Pressable>
        ))}
        <TextInput
          value={browseQuery}
          onChangeText={setBrowseQuery}
          placeholder="Search parties..."
          placeholderTextColor={phone.muted}
          style={{ flex: 1, minWidth: 80, height: 28, borderRadius: 14, paddingHorizontal: 10, backgroundColor: phone.surface, color: phone.ink, fontFamily: font.r, fontSize: 12 }}
          testID="parties-search"
        />
        {actions.includes("create") ? (
          <Pressable onPress={() => setCreating(true)} style={{ height: 28, paddingHorizontal: 10, borderRadius: 14, backgroundColor: phone.amber, justifyContent: "center" }} testID="create-party">
            <Text style={{ color: phone.amberInk, fontFamily: font.b, fontSize: 12 }}>Host Party</Text>
          </Pressable>
        ) : null}
        <AppearanceToggle compact />
      </View>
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

        <PhoneBrowseHero
          parties={[...(parties || []), ...openParties]}
          fallbackTitle="Available Star Parties"
          fallbackSubtitle="Resume a session you are in, or join an open party."
          onJoin={(party) => open(party)}
          onView={(party) => open(party)}
        />
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginTop: 8 }} testID="tonights-parties">
          <Text style={styles.section}>Tonight's Parties</Text>
          <Text style={styles.link}>See All &gt;</Text>
        </View>
        <View style={{ flexDirection: "row", gap: 8, paddingBottom: 8 }} testID="tonights-parties-shelf">
          {shelf.map((party) => (
            <Pressable key={party.id} onPress={() => open(party)} style={{ flex: 1, minWidth: 180, height: 64, borderRadius: 10, backgroundColor: phone.surface, borderWidth: StyleSheet.hairlineWidth, borderColor: phone.line, padding: 8, flexDirection: "row", gap: 8 }} testID={`shelf-${party.id}`}>
              <View style={{ width: 48, height: 48, borderRadius: 8, backgroundColor: phone.liveCanvas }} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: phone.ink, fontFamily: font.b, fontSize: 12 }} numberOfLines={1}>{partyTitle(party)}</Text>
                <Text style={{ color: phone.muted, fontFamily: font.r, fontSize: 11 }} numberOfLines={1}>{party.target?.name || "Target pending"}</Text>
                <View style={{ flexDirection: "row", gap: 4, marginTop: 2 }}>
                  <Text style={{ color: phone.amberInk, backgroundColor: phone.amber, overflow: "hidden", borderRadius: 8, paddingHorizontal: 6, fontFamily: font.b, fontSize: 10 }}>Join</Text>
                  <Text style={{ color: phone.ink, backgroundColor: phone.selected, overflow: "hidden", borderRadius: 8, paddingHorizontal: 6, fontFamily: font.sb, fontSize: 10 }}>Reserve</Text>
                </View>
              </View>
            </Pressable>
          ))}
        </View>
        <View style={styles.headActions}>
          <Pressable style={[styles.discover, light && { backgroundColor: "rgba(0,0,0,.06)" }]} onPress={() => router.push("/party/join")} testID="discover-join" accessibilityRole="button">
            <Text style={[styles.discoverText, light && { color: "#1D1D1F" }]}>Discover & Join</Text>
          </Pressable>
        </View>

        {error ? <ErrorRow text={error} /> : null}
        {parties === null && !error ? <Text style={styles.sub}>Loading parties…</Text> : null}

        {mineLive.length ? <Text style={styles.section}>Your parties</Text> : null}
        <View style={styles.grid}>
        {mineLive.map((p) => (
          <View key={p.id} style={[styles.gridItem, { width: `${100 / cols}%` }]}>
            <SwipeDeleteRow enabled={!!(p.is_host && (p.can_delete || !partyHasImagingData(p)))} onDelete={() => setPendingDelete(p)} deleteTestID={`party-delete-${p.id}`}>
            <PhonePartyCard
              party={p}
              mine
              onPrimary={() => open(p)}
              onView={() => open(p)}
              onRsvp={() => { void rsvpParty(p.id).then(() => load()).catch((err) => setError(err instanceof Error ? err.message : "Could not RSVP.")); }}
              testID={`party-${p.id}`}
            />
            {p.is_host || p.my_role === "co-host" ? <Pressable testID="party-switcher" onPress={() => router.push({ pathname: "/party/settings", params: { id: String(p.id) } })} style={{ alignSelf: "flex-end", minHeight: 44, justifyContent: "center" }}>
              <Text style={styles.link}>Party settings</Text>
            </Pressable> : null}
            </SwipeDeleteRow>
          </View>
        ))}
        </View>

        {openLive.length ? (
          <View testID="open-parties-section">
            <Text style={styles.section}>Live Now</Text>
            <View style={styles.grid}>
            {openLive.map((p) => (
              <View key={p.id} style={[styles.gridItem, { width: `${100 / cols}%` }]}>
              <PhonePartyCard
                party={p}
                mine={!!p.is_member}
                onPrimary={() => open(p)}
                onView={() => open(p)}
                onRsvp={() => { void rsvpParty(p.id).then(() => load()).catch((err) => setError(err instanceof Error ? err.message : "Could not RSVP.")); }}
                testID={`open-party-${p.id}`}
              />
              </View>
            ))}
            </View>
          </View>
        ) : null}

        {groupedMine.scheduled.length || groupedOpen.scheduled.length ? (
          <View testID="scheduled-parties-section" style={styles.hairline}>
            <Text style={styles.section}>Starting Tonight</Text>
            <View style={styles.grid}>
            {[...groupedMine.scheduled, ...groupedOpen.scheduled].filter((party, index, rows) => rows.findIndex((row) => row.id === party.id) === index).map((p) => (
              <View key={p.id} style={[styles.gridItem, { width: `${100 / cols}%` }]}>
              <PhonePartyCard
                party={p}
                mine={!!p.is_member || !!p.is_host}
                onPrimary={() => open(p)}
                onView={() => open(p)}
                onRsvp={() => { void rsvpParty(p.id).then(() => load()).catch((err) => setError(err instanceof Error ? err.message : "Could not RSVP.")); }}
                testID={`scheduled-party-${p.id}`}
              />
              </View>
            ))}
            </View>
          </View>
        ) : null}

        {history.length ? (
          <View testID="party-history" style={styles.hairline}>
            <Text style={styles.section}>Past parties</Text>
            <View style={styles.grid}>
            {history.map((p) => (
              <View key={p.id} style={[styles.gridItem, { width: `${100 / cols}%` }]}>
              <PhonePartyCard
                party={p}
                mine={false}
                onPrimary={() => open(p)}
                onView={() => open(p)}
                testID={`history-${p.id}`}
              />
              <Text style={styles.sub} testID={`history-download-${p.id}`}>
                {p.downloads_expired ? "Downloads expired" : (downloadCountdownLabel(p) || "Past party")}
              </Text>
              {!p.downloads_expired ? (
                <Pressable onPress={() => router.push("/library")} style={{ minHeight: 44, justifyContent: "center" }} testID={`history-download-btn-${p.id}`}>
                  <Text style={styles.link}>Download stacks</Text>
                </Pressable>
              ) : (
                <Text style={styles.sub}>Downloads are no longer available.</Text>
              )}
              </View>
            ))}
            </View>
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
            <PrimaryButton title="Sign in" height={34} onPress={() => router.push("/login")} testID="parties-signin" />
          </GlassCard>
        ) : null}

        <View style={[styles.dock, { paddingLeft: 0, paddingRight: 0 }]} testID="parties-footer">
          <Pressable style={styles.libRow} onPress={() => router.push("/library")} testID="open-library" accessibilityRole="button" accessibilityLabel="Library: saved masters and finished stacks">
            <Icon name="layers" size={16} color={phone.teal} />
            <Text style={styles.libText}>Masters & Library</Text>
            <Icon name="chev" size={14} color={phone.muted} />
          </Pressable>
          {!creating ? (
            <View style={styles.dockRow}>
              {actions.includes("create") ? (
                <Pressable onPress={openCreate} style={{ height: 28, paddingHorizontal: 12, borderRadius: 14, backgroundColor: phone.amber, justifyContent: "center" }} testID="create-party">
                  <Text style={{ color: phone.amberInk, fontFamily: font.b, fontSize: 12 }}>Mobile Host</Text>
                </Pressable>
              ) : null}
              <Pressable style={styles.joinBtn} onPress={() => router.push("/party/join")} testID="join-party" accessibilityRole="button">
                <Text style={styles.joinText}>Join</Text>
              </Pressable>
            </View>
          ) : null}
        </View>
      </ScrollView>
      <Modal visible={!!pendingDelete} transparent animationType="fade" onRequestClose={() => setPendingDelete(null)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <View style={{ flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", alignItems: "center", padding: 24 }}>
          <View style={{ width: 320, backgroundColor: phone.surface, borderRadius: 14, padding: 16, gap: 10, borderWidth: 1, borderColor: phone.line }} testID="party-delete-confirm">
            <Text style={styles.section}>Delete this party?</Text>
            <Text style={styles.sub}>This empty party has no frames or stacks. Deleting it cannot be undone.</Text>
            <View style={{ flexDirection: "row", justifyContent: "flex-end", gap: 8 }}>
              <Pressable onPress={() => setPendingDelete(null)} style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}>
                <Text style={styles.link}>Cancel</Text>
              </Pressable>
              <Pressable
                testID="party-delete-confirm-btn"
                onPress={() => {
                  const row = pendingDelete;
                  setPendingDelete(null);
                  if (!row) return;
                  void deleteParty(row.id).then(() => load()).catch((err) => setError(err instanceof Error ? err.message : "Could not delete the party."));
                }}
                style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}
              >
                <Text style={[styles.link, { color: phone.live }]}>Delete</Text>
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = themedSheet(() => ({
  screen: { flex: 1, height: "100%", minHeight: 0, backgroundColor: phone.canvas },
  column: { width: "100%", maxWidth: 1280, alignSelf: "center" },
  hero: { marginBottom: 8 },
  heading: { color: phone.ink, fontFamily: font.b, ...phoneType.heading, marginBottom: 4, letterSpacing: -0.67 },
  section: { color: phone.ink, fontFamily: font.b, ...phoneType.section, marginTop: 8, marginBottom: 10, letterSpacing: -0.22 },
  grid: { flexDirection: "row", flexWrap: "wrap", marginHorizontal: -6 },
  gridItem: { width: "50%", paddingHorizontal: 6, marginBottom: 12, flexGrow: 0 },
  hairline: { borderTopWidth: 1, borderTopColor: phone.hair, marginTop: 8, paddingTop: 8 },
  h2: { ...type.h2, color: phone.ink },
  sub: { color: phone.body, ...phoneType.body, fontFamily: font.r },
  link: { color: phone.teal, fontSize: 15, fontFamily: font.sb },
  headActions: { flexDirection: "row", marginTop: 10, marginBottom: 8 },
  discover: { height: 28, paddingHorizontal: 13, borderRadius: 14, backgroundColor: phone.selected, alignItems: "center", justifyContent: "center" },
  discoverText: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
  picked: { flexDirection: "row", alignItems: "center", gap: 10, height: 56, borderRadius: 14, backgroundColor: colors.accBg, borderWidth: 1, borderColor: "rgba(61,130,115,0.4)", paddingHorizontal: 14, marginVertical: 10 },
  pickedText: { color: colors.ink, fontSize: 16, fontFamily: font.sb, flex: 1 },
  empty: { alignItems: "center", gap: 8, paddingVertical: 48 },
  dock: { backgroundColor: "transparent", paddingTop: 8, gap: 8 },
  dockRow: { flexDirection: "row", gap: 8 },
  libRow: { minHeight: 28, height: 28, borderRadius: 0, backgroundColor: "transparent", flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 4, width: "100%" },
  libText: { color: phone.ink, fontSize: 13, fontFamily: font.sb, flex: 1 },
  joinBtn: { minHeight: 28, height: 28, paddingHorizontal: 14, borderRadius: 14, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center" },
  joinText: { color: phone.amberInk, fontFamily: font.b, fontSize: 12 },
  history: { borderWidth: 1, borderColor: phone.line, borderRadius: 16, padding: 14, marginBottom: 8, backgroundColor: phone.surface },
  historyTitle: { color: phone.ink, fontFamily: font.sb, fontSize: 16 },
  closedBadge: { color: phone.muted, fontFamily: font.b, fontSize: 13, letterSpacing: 0.6, marginTop: 4 },
}));
