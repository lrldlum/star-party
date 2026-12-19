// v5 Parties: my ACTIVE parties as 176 pt art cards, then every other open live party, a plain
// "No active parties" empty state, a Masters & Library row and a sticky Join dock.
// Creating a party is the Windows host. A phone only joins.
// Create: search Messier / NGC / IC / names, take the target read from your ASIAIR, or type RA / Dec; optional name;
// voting is optional ("Let everyone vote instead"). Radius / map discovery is Phase 2 and not shown.
import { Image as ExpoImage } from "expo-image";
import { Stack, useFocusEffect, useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api, getToken } from "../../src/api";
import { HeaderAvatar } from "../../src/HeaderAvatar";
import { ReconnectChip } from "../../src/ReconnectBanner";
import { RigSheet, type RigSheetData } from "../../src/RigSheet";
import type { PartyMemberInfo } from "../../src/parties";
import { useAsiair } from "../../src/asiair/rn/controller";
import { isDesktopHostShell, partyActions } from "../../src/hosting";
import { StarboardParties } from "../../src/StarboardPartyList";
import { createParty, listJoinable, listMyParties, listOpenParties, suggestTarget, type PartySummary, type TargetCard, type TargetPick } from "../../src/parties";
import { formatPartyTime } from "../../src/partyTime";
import { cleanName, defaultPartyName, NAME_MAX } from "../../src/partyName";
import { TargetSearch } from "../../src/TargetSearch";
import { colors, font, type } from "../../src/theme";
import { bg } from "../../src/v5/art";
import { PartyCard } from "../../src/v5/PartyCard";
import { ErrorRow, Field, GhostButton, GlassCard, Icon, Label, PrimaryButton, useBottomPad, useScreenPadding } from "../../src/v5/ui";

export default function PartyList() {
  if (isDesktopHostShell()) return <StarboardParties />;
  return <PhonePartyList />;
}

function PhonePartyList() {
  const router = useRouter();
  const { create: createRequested } = useLocalSearchParams<{ create?: string }>();
  const s = useAsiair();
  const ins = useSafeAreaInsets();
  const bpad = useBottomPad();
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
  const [rigSheet, setRigSheet] = useState<RigSheetData | null>(null);

  // 02: tap a member on a party card -> their rig sheet (party members only; others see the card row only)
  async function openMember(p: PartySummary, m: PartyMemberInfo) {
    setRigSheet({ ...m });
    try { setRigSheet(await api(`/api/parties/${p.id}/members/${m.id}/rig`)); } catch { /* keep the card's data */ }
  }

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
      const p = await createParty(target, voting, voting ? undefined : cleanName(name) || undefined);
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
    if (desktopHost && createRequested === "1") {
      router.setParams({ create: "" });
      void openCreate();
    }
  }, [createRequested, desktopHost]);
  const empty = parties !== null && !parties.length && !openParties.length && !history.length;
  return (
    <View style={styles.screen} testID="parties">
      {signedIn ? <Stack.Screen options={{ headerRight: () => (
        <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}><ReconnectChip /><HeaderAvatar partyId={(parties || [])[0]?.id ?? null} /></View>
      ) }} /> : null}
      <ExpoImage source={bg.app} contentFit="cover" style={StyleSheet.absoluteFill} pointerEvents="none" />
      <ScrollView
        style={{ flex: 1 }}
        contentContainerStyle={[pad, { paddingTop: 12, paddingBottom: 24 }, styles.column]}
        keyboardShouldPersistTaps="handled"
        refreshControl={<RefreshControl refreshing={refreshing} tintColor={colors.ink2} onRefresh={async () => { setRefreshing(true); await load(); setRefreshing(false); }} />}
      >
        {creating && actions.includes("create") ? (
          <GlassCard testID="create-panel" style={{ gap: 4 }}>
            <Text style={styles.h2}>New party</Text>
            <Text style={styles.sub}>Pick the target everyone will shoot.</Text>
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

        {error ? <ErrorRow text={error} /> : null}
        {parties === null && !error ? <Text style={styles.sub}>Loading parties…</Text> : null}

        {(parties || []).length ? <Label style={{ marginTop: 8 }}>YOUR PARTIES</Label> : null}
        {(parties || []).map((p) => (
          <View key={p.id}>
            <PartyCard p={p} onPress={() => open(p)} onMember={(m) => openMember(p, m)} testID={`party-${p.id}`} />
            {p.is_host || p.my_role === "co-host" ? <Pressable testID="party-switcher" onPress={() => router.push({ pathname: "/party/settings", params: { id: String(p.id) } })} style={{ alignSelf: "flex-end", paddingVertical: 4 }}>
              <Text style={styles.link}>Party settings</Text>
            </Pressable> : null}
          </View>
        ))}

        {openParties.length ? (
          <View testID="open-parties-section">
            <Label>{signedIn ? "OPEN LIVE PARTIES · JOIN ONE" : "LIVE NOW"}</Label>
            {openParties.map((p) => <PartyCard key={p.id} p={p} onPress={() => open(p)} onMember={p.is_member ? (m) => openMember(p, m) : undefined} testID={`open-party-${p.id}`} />)}
          </View>
        ) : null}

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
            <Text style={styles.h2}>No active parties</Text>
            <Text style={styles.sub}>{actions.includes("create") ? "Create one, or join one." : "Join a party. Parties are started on the computer."}</Text>
          </View>
        ) : null}

        {!signedIn ? (
          <GlassCard style={{ marginTop: 8, gap: 10 }}>
            <Text style={styles.sub}>Sign in to join a party, chat and upload from your ASIAIR.</Text>
            <PrimaryButton title="Sign in" height={50} onPress={() => router.push("/login")} testID="parties-signin" />
          </GlassCard>
        ) : null}
      </ScrollView>

      <RigSheet data={rigSheet} onClose={() => setRigSheet(null)} testID="member-rig-sheet" />
      <View style={[styles.dock, { paddingBottom: bpad, paddingLeft: pad.paddingLeft, paddingRight: pad.paddingRight }]}>
        <Pressable style={styles.libRow} onPress={() => router.push("/library")} testID="open-library" accessibilityRole="button" accessibilityLabel="Library: saved masters and finished stacks">
          <Icon name="layers" size={18} color={colors.acc} />
          <Text style={styles.libText}>Masters & Library</Text>
          <Icon name="chev" size={16} color={colors.ink3} />
        </Pressable>
        {!creating ? (
          <View style={[styles.dockRow, styles.column]}>
            {actions.includes("create") ? (
              <PrimaryButton title="Create party" onPress={openCreate} style={{ flex: 1.4 }} testID="create-party" />
            ) : null}
            <GhostButton title="Join" height={56} tone={colors.ink} onPress={() => router.push("/party/join")} style={{ flex: actions.includes("create") ? 1 : undefined }} testID="join-party" />
          </View>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg },
  column: { width: "100%", maxWidth: 720, alignSelf: "center" },
  h2: { ...type.h2, color: colors.ink },
  sub: { color: colors.ink2, fontSize: 14, lineHeight: 19, fontFamily: font.r },
  link: { color: colors.acc, fontSize: 15, fontFamily: font.sb },
  picked: { flexDirection: "row", alignItems: "center", gap: 10, height: 56, borderRadius: 14, backgroundColor: colors.accBg, borderWidth: 1, borderColor: "rgba(61,130,115,0.4)", paddingHorizontal: 14, marginVertical: 10 },
  pickedText: { color: colors.ink, fontSize: 16, fontFamily: font.sb, flex: 1 },
  empty: { alignItems: "center", gap: 8, paddingVertical: 48 },
  dock: { backgroundColor: colors.composer, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 10, gap: 10 },
  dockRow: { flexDirection: "row", gap: 10 },
  libRow: { height: 48, borderRadius: 16, backgroundColor: colors.glass, borderWidth: 1, borderColor: colors.hair, flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 14, width: "100%", maxWidth: 720, alignSelf: "center" },
  libText: { color: colors.ink, fontSize: 15, fontFamily: font.sb, flex: 1 },
  history: { borderWidth: 1, borderColor: colors.line, borderRadius: 16, padding: 12, marginBottom: 8, backgroundColor: colors.glass },
  historyTitle: { color: colors.ink, fontFamily: font.sb, fontSize: 16 },
  closedBadge: { color: colors.ink3, fontFamily: font.b, fontSize: 12, letterSpacing: 0.6, marginTop: 4 },
});
