// Party Live View: clean livestream layout — just the zoomable stacked target image and live user chat.
// Portrait puts the target image on top and live chat underneath; landscape puts the target image on the
// left and the live chat panel on the right. Secondary controls (ASIAIR watch, invite, rename, change target,
// master tabs, sky view, rig picker, leaderboard) live cleanly in the Tools sheet so the stream stays uncluttered.
import { activateKeepAwakeAsync, deactivateKeepAwake } from "expo-keep-awake";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import {
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  Share,
  StyleSheet,
  Text,
  TextInput,
  useWindowDimensions,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api, getServer, getToken } from "../../src/api";
import { useAsiair } from "../../src/asiair/rn/controller";
import { BackButton } from "../../src/BackButton";
import { WatchCard } from "../../src/LivePreview";
import { computeLiveStageLayout, formatLiveMeta } from "../../src/liveLayout";
import { changePartyTarget, joinParty, leaveParty, renameParty, type PartyMemberInfo } from "../../src/parties";
import { PartyChat } from "../../src/PartyChat";
import { cleanName, displayName, inviteText, nameError, NAME_MAX } from "../../src/partyName";
import { subscribeParty } from "../../src/partySocket";
import { joinRig, type Rig } from "../../src/rigs";
import { TargetSearch } from "../../src/TargetSearch";
import { colors } from "../../src/theme";
import { ZoomableLiveImage } from "../../src/ZoomableLiveImage";

export default function PartyRoom() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const win = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const asiairState = useAsiair();

  const [data, setData] = useState<any>(null);
  const [error, setError] = useState("");
  const [server, setServerUrl] = useState("");
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [rigId, setRigId] = useState<number | null>(null);
  const [toolsOpen, setToolsOpen] = useState(false);
  const [changing, setChanging] = useState(false);
  const [changeBusy, setChangeBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [renaming, setRenaming] = useState<string | null>(null);
  const [stageSize, setStageSize] = useState<{ w: number; h: number } | null>(null);
  const [membershipBusy, setMembershipBusy] = useState(false);

  const watchActive =
    asiairState.watch?.status === "watching" && asiairState.watch.partyId === String(id);

  // Keep the screen awake while watching for new ASIAIR subs even when WatchCard is inside the Tools sheet.
  useEffect(() => {
    if (!watchActive) return;
    try { activateKeepAwakeAsync("star-party-watch").catch(() => {}); } catch { /* unavailable */ }
    return () => { try { deactivateKeepAwake("star-party-watch").catch?.(() => {}); } catch { /* unavailable */ } };
  }, [watchActive]);

  const load = useCallback(async () => {
    try {
      setServerUrl(await getServer());
      setData(await api(`/api/parties/${id}`));
      setError("");
      if (!rigs.length) api("/api/me/rigs").then((r) => setRigs(r.rigs || [])).catch(() => {});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open the room.");
    }
  }, [id]);

  useEffect(() => {
    load();
    const timer = setInterval(load, 3000);
    const unsubscribe = subscribeParty(
      String(id),
      { onMessage: () => load(), onOpen: () => load() },
      { url: getServer, token: getToken },
    );
    return () => {
      clearInterval(timer);
      unsubscribe();
    };
  }, [id, load]);

  async function changeTarget(t: { name?: string; ra?: number; dec?: number }) {
    setChangeBusy(true);
    setError("");
    try {
      const r = await changePartyTarget(String(id), t);
      await load();
      setChanging(false);
      setNotice(r.change?.message ?? "");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the target.");
    } finally {
      setChangeBusy(false);
    }
  }

  async function saveName() {
    if (renaming === null || nameError(renaming)) return;
    setChangeBusy(true);
    try {
      await renameParty(String(id), cleanName(renaming));
      setRenaming(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not rename the party.");
    } finally {
      setChangeBusy(false);
    }
  }

  async function handleJoin() {
    if (membershipBusy) return;
    setMembershipBusy(true);
    setError("");
    try {
      await joinParty(String(id));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not join this party.");
    } finally {
      setMembershipBusy(false);
    }
  }

  async function handleLeave() {
    if (membershipBusy) return;
    setMembershipBusy(true);
    setError("");
    try {
      await leaveParty(String(id), false);
      setToolsOpen(false);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not leave this party.");
    } finally {
      setMembershipBusy(false);
    }
  }

  const headerPadTop = insets.top + 4;
  const sidePadL = Math.max(10, insets.left);
  const sidePadR = Math.max(10, insets.right);

  if (!data) {
    return (
      <View style={[styles.screen, { paddingTop: headerPadTop, paddingLeft: sidePadL, paddingRight: sidePadR }]}>
        <View style={styles.topBar}>
          <BackButton fallback="/party" />
          <Text style={styles.muted}>{error || "Opening the room…"}</Text>
        </View>
      </View>
    );
  }

  const party = data.party;
  const stack = party.stack;
  const hours = stack ? (stack.total_exposure / 3600).toFixed(2) : "0.00";
  const stageW = stageSize?.w ?? Math.max(1, win.width - insets.left - insets.right);
  const stageH = stageSize?.h ?? Math.max(1, win.height - headerPadTop - 48);
  const layout = computeLiveStageLayout(stageW, stageH);
  const metaLine = formatLiveMeta({
    status: party.status,
    accepted: stack?.accepted_count ?? 0,
    totalExposureSec: stack?.total_exposure ?? 0,
    memberCount: party.member_count ?? 0,
  });

  const openWizard = () => {
    setToolsOpen(false);
    router.push({
      pathname: "/asiair",
      params: {
        party: String(id),
        name: stack ? stack.name : "Star Party stack",
        rig: String(joinRig(rigs, rigId) ?? ""),
      },
    });
  };

  return (
    <View style={[styles.screen, { paddingTop: headerPadTop }]}>
      {/* Compact single-row livestream header */}
      <View style={[styles.topBar, { paddingLeft: sidePadL, paddingRight: sidePadR }]}>
        <BackButton fallback="/party" />
        <View style={styles.titleBlock}>
          <Text style={styles.topTitle} numberOfLines={1} testID="party-name">{displayName(party)}</Text>
          <View style={styles.metaRow}>
            <Text style={styles.metaText} numberOfLines={1} testID="live-counts">{metaLine}</Text>
            {watchActive ? (
              <Pressable onPress={() => setToolsOpen(true)} style={styles.watchBadge} hitSlop={6}>
                <Text style={styles.watchBadgeText}>● Watching</Text>
              </Pressable>
            ) : null}
          </View>
        </View>
        <View style={styles.topActions}>
          {!party.is_member && party.status !== "closed" ? (
            <Pressable style={styles.asiairPill} onPress={handleJoin} disabled={membershipBusy} testID="top-join-party" hitSlop={6}>
              <Text style={styles.asiairPillText}>{membershipBusy ? "Joining…" : "Join"}</Text>
            </Pressable>
          ) : party.status !== "closed" ? (
            <Pressable style={styles.asiairPill} onPress={openWizard} testID="open-wizard" hitSlop={6}>
              <Text style={styles.asiairPillText}>ASIAIR</Text>
            </Pressable>
          ) : null}
          <Pressable
            style={styles.moreBtn}
            onPress={() => setToolsOpen(true)}
            accessibilityRole="button"
            accessibilityLabel="Party tools and details"
            testID="party-tools-btn"
            hitSlop={8}
          >
            <Text style={styles.moreText}>⋯</Text>
          </Pressable>
        </View>
      </View>

      {error ? (
        <Text style={styles.inlineError} numberOfLines={1}>{error}</Text>
      ) : null}

      {/* Main Livestream Stage: Portrait (image top + chat bottom) | Landscape (image left + chat right) */}
      <KeyboardAvoidingView
        style={styles.flex1}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
        keyboardVerticalOffset={0}
      >
        <View
          style={[
            styles.stage,
            {
              flexDirection: layout.direction,
              paddingLeft: layout.isLandscape ? insets.left : 0,
              paddingRight: layout.isLandscape ? insets.right : 0,
            },
          ]}
          onLayout={(e) => {
            const { width, height } = e.nativeEvent.layout;
            const innerW = width > height ? width - insets.left - insets.right : width;
            if (innerW > 0 && height > 0) setStageSize({ w: innerW, h: height });
          }}
          testID={layout.isLandscape ? "live-layout-landscape" : "live-layout-portrait"}
        >
          <ZoomableLiveImage
            stack={stack}
            server={server}
            partyId={String(id)}
            width={layout.imageWidth}
            height={layout.imageHeight}
            title={displayName(party)}
          />
          <View
            style={[
              styles.chatPane,
              layout.isLandscape
                ? { width: layout.chatWidth, borderLeftWidth: 1, borderLeftColor: colors.line }
                : { flex: 1, borderTopWidth: 1, borderTopColor: colors.line },
            ]}
          >
            <PartyChat
              partyId={String(id)}
              isHost={!!party.is_host}
              isMember={!!party.is_member}
              variant="stream"
              onJoin={handleJoin}
              onRead={() => setData((d: any) => (d && d.chat_unread ? { ...d, chat_unread: 0 } : d))}
            />
          </View>
        </View>
      </KeyboardAvoidingView>

      {/* Secondary party controls tucked cleanly out of the livestream */}
      <Modal
        visible={toolsOpen}
        animationType="slide"
        transparent
        onRequestClose={() => setToolsOpen(false)}
        supportedOrientations={["portrait", "landscape"]}
      >
        <View style={styles.sheetBackdrop}>
          <Pressable style={styles.sheetScrim} onPress={() => setToolsOpen(false)} />
          <View style={[styles.sheet, { paddingBottom: Math.max(20, insets.bottom + 12) }]} testID="party-tools-sheet">
            <View style={styles.sheetHeader}>
              <Text style={styles.sheetTitle}>{displayName(party)}</Text>
              <Pressable onPress={() => setToolsOpen(false)} hitSlop={10} testID="party-tools-close">
                <Text style={styles.link}>Done</Text>
              </Pressable>
            </View>
            <ScrollView contentContainerStyle={{ paddingBottom: 24 }}>
              <Text style={styles.muted}>
                {party.night_label.toUpperCase()} · {party.status.toUpperCase()} · {hours} h · {stack ? stack.accepted_count : 0} subs
                {party.host?.display_name ? ` · Host ${party.host.display_name}` : ""}
              </Text>
              {party.name && party.target?.name ? (
                <Text style={styles.body} testID="party-target">Target: {party.target.name}</Text>
              ) : null}

              <WatchCard partyId={String(id)} />

              <View style={styles.sheetLinks}>
                <Pressable onPress={() => Share.share({ message: inviteText(party, server) }).catch(() => {})} testID="invite" accessibilityRole="button">
                  <Text style={styles.link}>Invite · party #{party.id}</Text>
                </Pressable>
                {party.is_host ? (
                  <Pressable onPress={() => setRenaming(displayName(party))} testID="rename-party" accessibilityRole="button">
                    <Text style={styles.link}>Rename party</Text>
                  </Pressable>
                ) : null}
                {party.is_host && party.status !== "closed" ? (
                  <Pressable onPress={() => { setNotice(""); setChanging((c) => !c); }} testID="change-target" accessibilityRole="button">
                    <Text style={styles.link}>{changing ? "Cancel target change" : "Change target"}</Text>
                  </Pressable>
                ) : null}
              </View>

              {renaming !== null ? (
                <View testID="rename-panel" style={{ marginTop: 8 }}>
                  <TextInput
                    style={styles.input}
                    value={renaming}
                    onChangeText={setRenaming}
                    maxLength={NAME_MAX}
                    autoFocus
                    testID="rename-input"
                    placeholder="Give your party a name"
                    placeholderTextColor={colors.muted}
                    accessibilityLabel="Party name"
                  />
                  {nameError(renaming) ? <Text style={styles.error}>{nameError(renaming)}</Text> : null}
                  <View style={styles.row}>
                    <Pressable onPress={saveName} disabled={changeBusy || !!nameError(renaming)} testID="rename-save">
                      <Text style={styles.link}>Save name</Text>
                    </Pressable>
                    <Pressable onPress={() => setRenaming(null)}>
                      <Text style={styles.link}>Cancel</Text>
                    </Pressable>
                  </View>
                </View>
              ) : null}

              {changing ? (
                <View style={{ marginTop: 8 }} testID="change-target-panel">
                  <Text style={styles.muted}>Pick the new target. Subs already stacked stay in their own stack; new subs start a fresh stack.</Text>
                  <TargetSearch busy={changeBusy} cta="Change target" onPick={(t) => changeTarget(t)} />
                </View>
              ) : null}

              {notice ? <Text style={styles.muted} testID="change-notice">{notice}</Text> : null}
              {party.previous_stacks?.length ? (
                <Text style={styles.muted}>
                  Earlier target: {party.previous_stacks.map((p: any) => `${p.accepted} sub(s) kept in “${p.name}”`).join(", ")}
                </Text>
              ) : null}

              <Pressable
                style={styles.ghostButton}
                onPress={() => { setToolsOpen(false); router.push({ pathname: "/master", params: { party: String(id) } }); }}
                accessibilityLabel="Open master tabs: Color, L, R, G, B, Ha, OIII, SII and Blend"
              >
                <Text style={styles.ghostText}>Master tabs · Color, mono filters, Ha blend</Text>
              </Pressable>
              <Pressable
                style={styles.ghostButton}
                onPress={() => { setToolsOpen(false); router.push({ pathname: "/sky", params: { party: String(id) } }); }}
                accessibilityLabel="Sky view: everyone's field of view on the target"
              >
                <Text style={styles.ghostText}>Sky view · everyone's frames</Text>
              </Pressable>

              {party.status === "live" ? (
                <>
                  <Text style={styles.h}>Shooting with</Text>
                  {rigs.length ? (
                    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
                      {rigs.map((r) => {
                        const on = r.id === joinRig(rigs, rigId);
                        return (
                          <Pressable
                            key={r.id}
                            onPress={() => setRigId(r.id)}
                            accessibilityRole="radio"
                            accessibilityState={{ checked: on }}
                            style={[styles.rigChip, on && styles.rigChipOn]}
                          >
                            <Text style={[styles.body, on && { color: colors.amberInk, fontWeight: "700" }]}>{r.name}</Text>
                            <Text style={[styles.rigSub, on && { color: colors.amberInk }]}>{r.computed.label}</Text>
                          </Pressable>
                        );
                      })}
                    </ScrollView>
                  ) : (
                    <Pressable onPress={() => { setToolsOpen(false); router.push("/profile/rig"); }}>
                      <Text style={styles.link}>Add your rig (camera + scope) ›</Text>
                    </Pressable>
                  )}
                </>
              ) : null}

              {party.status !== "closed" ? (
                <Pressable style={styles.button} onPress={openWizard}>
                  <Text style={styles.buttonText}>Upload from ASIAIR</Text>
                </Pressable>
              ) : null}

              {(() => {
                const members: PartyMemberInfo[] = data.members || party.members || [];
                return members.length ? (
                  <View testID="party-members">
                    <Text style={styles.h}>In this room ({members.length})</Text>
                    <View style={styles.memberChips}>
                      {members.map((m) => (
                        <View key={m.id} style={[styles.memberChip, m.is_host && styles.memberChipHost]}>
                          <Text style={styles.memberChipText}>
                            {m.display_name}{m.is_host ? " · Host" : ""}
                          </Text>
                        </View>
                      ))}
                    </View>
                  </View>
                ) : null;
              })()}

              {party.is_member && !party.is_host && party.status !== "closed" ? (
                <Pressable style={styles.ghostButton} onPress={handleLeave} disabled={membershipBusy} testID="leave-party">
                  <Text style={[styles.ghostText, { color: colors.rose }]}>{membershipBusy ? "Leaving…" : "Leave party"}</Text>
                </Pressable>
              ) : null}

              {data.leaderboard?.length ? (
                <>
                  <Text style={styles.h}>Leaderboard</Text>
                  {data.leaderboard.map((row: any, index: number) => (
                    <Text key={row.display_name} style={styles.body}>
                      {index + 1}. {row.display_name} · {row.minutes} min · {row.sub_count} subs
                    </Text>
                  ))}
                </>
              ) : null}
            </ScrollView>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg },
  flex1: { flex: 1 },
  topBar: {
    flexDirection: "row",
    alignItems: "center",
    minHeight: 42,
    paddingBottom: 6,
    borderBottomWidth: 1,
    borderBottomColor: colors.line,
    gap: 8,
  },
  titleBlock: { flex: 1, minWidth: 0 },
  topTitle: { color: colors.ink, fontSize: 16, fontWeight: "700" },
  metaRow: { flexDirection: "row", alignItems: "center", gap: 8, marginTop: 1 },
  metaText: { color: colors.muted, fontSize: 11 },
  watchBadge: {
    backgroundColor: "rgba(91, 212, 198, 0.14)",
    borderColor: colors.teal,
    borderWidth: 1,
    borderRadius: 999,
    paddingHorizontal: 7,
    paddingVertical: 1,
  },
  watchBadgeText: { color: colors.teal, fontSize: 10, fontWeight: "700" },
  topActions: { flexDirection: "row", alignItems: "center", gap: 8 },
  asiairPill: {
    backgroundColor: colors.amber,
    borderRadius: 999,
    paddingHorizontal: 11,
    paddingVertical: 5,
  },
  asiairPillText: { color: colors.amberInk, fontSize: 12, fontWeight: "700" },
  moreBtn: {
    width: 32,
    height: 32,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.line,
    alignItems: "center",
    justifyContent: "center",
  },
  moreText: { color: colors.ink, fontSize: 18, fontWeight: "700", lineHeight: 20 },
  inlineError: {
    color: "#ff8a80",
    fontSize: 12,
    paddingHorizontal: 12,
    paddingVertical: 4,
    backgroundColor: "rgba(255, 138, 128, 0.1)",
  },
  stage: { flex: 1, overflow: "hidden" },
  chatPane: { backgroundColor: colors.bg, overflow: "hidden" },
  sheetBackdrop: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(0,0,0,0.55)" },
  sheetScrim: { flex: 1 },
  sheet: {
    maxHeight: "82%",
    backgroundColor: "#091420",
    borderTopLeftRadius: 20,
    borderTopRightRadius: 20,
    borderTopWidth: 1,
    borderColor: colors.line,
    paddingHorizontal: 16,
    paddingTop: 14,
  },
  sheetHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingBottom: 10,
    borderBottomWidth: 1,
    borderBottomColor: colors.line,
    marginBottom: 8,
  },
  sheetTitle: { color: colors.ink, fontSize: 18, fontWeight: "700", flex: 1, marginRight: 12 },
  sheetLinks: { flexDirection: "row", flexWrap: "wrap", gap: 16, marginTop: 12 },
  rigChip: { minHeight: 54, borderRadius: 14, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 12, paddingVertical: 8, justifyContent: "center" },
  rigChipOn: { backgroundColor: colors.amber, borderColor: colors.amber },
  rigSub: { color: colors.muted, fontSize: 12, marginTop: 2 },
  muted: { color: colors.muted, marginTop: 6, fontSize: 13 },
  h: { color: colors.ink, fontSize: 16, fontWeight: "700", marginTop: 16, marginBottom: 6 },
  body: { color: colors.ink, marginTop: 4 },
  row: { flexDirection: "row", gap: 16, marginTop: 8 },
  input: { backgroundColor: "#0b141e", color: colors.ink, borderColor: colors.line, borderWidth: 1, borderRadius: 10, padding: 12, marginTop: 8 },
  button: { backgroundColor: colors.amber, borderRadius: 999, padding: 12, alignItems: "center", marginTop: 14 },
  buttonText: { color: colors.amberInk, fontWeight: "700" },
  ghostButton: { borderColor: colors.line, borderWidth: 1, borderRadius: 999, padding: 12, alignItems: "center", marginTop: 10, minHeight: 46, justifyContent: "center" },
  ghostText: { color: colors.teal, fontWeight: "600" },
  link: { color: colors.teal, fontWeight: "600" },
  memberChips: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 4 },
  memberChip: { borderRadius: 999, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 10, paddingVertical: 5, backgroundColor: "#0c1826" },
  memberChipHost: { borderColor: colors.amber },
  memberChipText: { color: colors.ink, fontSize: 13, fontWeight: "600" },
  error: { color: colors.rose, marginTop: 6 },
});
