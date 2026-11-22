import { useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { Dimensions, Image, Pressable, ScrollView, Share, StyleSheet, Text, TextInput, View } from "react-native";
import { api, getServer, getToken } from "../../src/api";
import { colors } from "../../src/theme";
import { joinRig, type Rig } from "../../src/rigs";
import { PartyChat } from "../../src/PartyChat";
import { LivePreview, WatchCard } from "../../src/LivePreview";
import { changePartyTarget, renameParty } from "../../src/parties";
import { cleanName, displayName, inviteText, nameError, NAME_MAX } from "../../src/partyName";
import { TargetSearch } from "../../src/TargetSearch";
import { subscribeParty } from "../../src/partySocket";

export default function PartyRoom() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState("");
  const [split, setSplit] = useState(50);
  const [server, setServerUrl] = useState("");
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [rigId, setRigId] = useState<number | null>(null);
  const [tab, setTab] = useState<"room" | "chat">("room");
  const [changing, setChanging] = useState(false);
  const [changeBusy, setChangeBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [renaming, setRenaming] = useState<string | null>(null); // the draft while the host edits the name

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
    const timer = setInterval(load, 3000); // live view: every new sub bumps the stack version
    // The server pushes each new live preview, target change and chat here (one shared socket per party: two
    // mounted rooms used to open two and load everything twice); it reconnects after the tunnel or Wi-Fi drops.
    const unsubscribe = subscribeParty(String(id), { onMessage: () => load(), onOpen: () => load() },
      { url: getServer, token: getToken });
    return () => {
      clearInterval(timer);
      unsubscribe();
    };
  }, [id, load]);

  async function act(path: string, method = "POST") {
    try {
      await api(path, { method });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not stick.");
    }
  }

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

  if (!data) return <View style={styles.screen}><Text style={styles.muted}>{error || "Opening the room…"}</Text></View>;
  const party = data.party;
  const stack = party.stack;
  const hours = stack ? (stack.total_exposure / 3600).toFixed(2) : "0.00";
  const frameWidth = Dimensions.get("window").width - 32;
  return (
    <ScrollView style={styles.screen} contentContainerStyle={{ paddingBottom: 120 }}>
      <Text style={styles.kicker}>{party.night_label.toUpperCase()} · {party.status.toUpperCase()}</Text>
      {renaming !== null ? (
        <View testID="rename-panel">
          <TextInput style={styles.input} value={renaming} onChangeText={setRenaming} maxLength={NAME_MAX} autoFocus testID="rename-input"
            placeholder="Give your party a name" placeholderTextColor={colors.muted} accessibilityLabel="Party name" />
          {nameError(renaming) ? <Text style={styles.error}>{nameError(renaming)}</Text> : null}
          <View style={styles.row}>
            <Pressable onPress={saveName} disabled={changeBusy || !!nameError(renaming)} testID="rename-save"><Text style={styles.link}>Save name</Text></Pressable>
            <Pressable onPress={() => setRenaming(null)}><Text style={styles.link}>Cancel</Text></Pressable>
          </View>
        </View>
      ) : (
        <View style={styles.row}>
          <Text style={[styles.title, { flexShrink: 1 }]} testID="party-name">{displayName(party)}</Text>
          {party.is_host ? (
            <Pressable onPress={() => setRenaming(displayName(party))} hitSlop={10} testID="rename-party" accessibilityRole="button" accessibilityLabel="Rename party">
              <Text style={[styles.link, { fontSize: 20, marginTop: 6 }]}>✎</Text>
            </Pressable>
          ) : null}
        </View>
      )}
      {party.name && party.target?.name ? <Text style={styles.body} testID="party-target">{party.target.name}</Text> : null}
      {party.host?.display_name ? <Text style={styles.muted}>Host {party.host.display_name}{party.member_count ? ` · ${party.member_count} ${party.member_count === 1 ? "member" : "members"}` : ""}</Text> : null}
      {party.is_host && party.status !== "closed" ? (
        changing ? (
          <View style={{ marginTop: 8 }} testID="change-target-panel">
            <Text style={styles.muted}>Pick the new target. Subs already stacked stay in their own stack (still downloadable); new subs start a fresh stack.</Text>
            <TargetSearch busy={changeBusy} cta="Change target" onPick={(t) => changeTarget(t)} />
            <Pressable onPress={() => setChanging(false)}><Text style={styles.link}>Cancel</Text></Pressable>
          </View>
        ) : (
          <Pressable onPress={() => { setNotice(""); setChanging(true); }} testID="change-target" accessibilityRole="button"><Text style={styles.link}>Change target</Text></Pressable>
        )
      ) : null}
      <Pressable onPress={() => Share.share({ message: inviteText(party, server) }).catch(() => {})} testID="invite" accessibilityRole="button">
        <Text style={styles.link}>Invite · party #{party.id}</Text>
      </Pressable>
      {notice ? <Text style={styles.muted} testID="change-notice">{notice}</Text> : null}
      {error && data ? <Text style={{ color: "#ff8a80" }}>{error}</Text> : null}
      {party.previous_stacks?.length ? (
        <Text style={styles.muted}>Earlier target: {party.previous_stacks.map((p: any) => `${p.accepted} sub(s) kept in “${p.name}”`).join(", ")}</Text>
      ) : null}
      <View style={styles.tabs}>
        {(["room", "chat"] as const).map((t) => (
          <Pressable key={t} onPress={() => setTab(t)} style={[styles.tab, tab === t && styles.tabOn]} accessibilityRole="tab" accessibilityState={{ selected: tab === t }} testID={`tab-${t}`}>
            <Text style={[styles.tabText, tab === t && styles.tabTextOn]}>{t === "room" ? "Live view" : "Chat"}</Text>
            {t === "chat" && tab !== "chat" && (data.chat_unread || 0) > 0 ? (
              <View style={styles.badge} testID="chat-badge"><Text style={styles.badgeText}>{data.chat_unread > 99 ? "99+" : data.chat_unread}</Text></View>
            ) : null}
          </Pressable>
        ))}
      </View>
      {tab === "chat" ? (
        <PartyChat partyId={String(id)} isHost={!!party.is_host} isMember={!!party.is_member}
          onJoin={async () => { await api(`/api/parties/${id}/join`, { method: "POST" }); await load(); }}
          onRead={() => setData((d: any) => (d && d.chat_unread ? { ...d, chat_unread: 0 } : d))} />
      ) : (
        <>
      {stack?.before_url ? (
        <View style={styles.frame}>
          <Image source={{ uri: server + stack.preview_url }} style={styles.preview} />
          <View style={[styles.before, { width: frameWidth * split / 100 }]}>
            <Image source={{ uri: server + stack.before_url }} style={{ width: frameWidth, height: 220 }} />
          </View>
        </View>
      ) : (
        <LivePreview stack={stack} server={server} partyId={String(id)} width={frameWidth} title={displayName(party)} />
      )}
      <WatchCard partyId={String(id)} />
      <Text style={styles.muted}>{hours} h · {stack ? stack.accepted_count : 0} subs · all filters{stack?.before_url ? " · drag the split between the last two masters" : ""}</Text>
      {stack?.before_url ? (
        <View style={styles.row}>
          <Pressable onPress={() => setSplit(Math.max(0, split - 10))}><Text style={styles.link}>Before</Text></Pressable>
          <Pressable onPress={() => setSplit(Math.min(100, split + 10))}><Text style={styles.link}>After</Text></Pressable>
        </View>
      ) : null}
      <Pressable style={styles.ghostButton} onPress={() => router.push({ pathname: "/master", params: { party: String(id) } })}
        accessibilityLabel="Open master tabs: Color, L, R, G, B, Ha, OIII, SII and Blend">
        <Text style={styles.ghostText}>Master tabs · Color, mono filters, Ha blend</Text>
      </Pressable>
      <Pressable style={styles.ghostButton} onPress={() => router.push({ pathname: "/sky", params: { party: String(id) } })}
        accessibilityLabel="Sky view: everyone's field of view on the target">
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
                  <Pressable key={r.id} onPress={() => setRigId(r.id)} accessibilityRole="radio" accessibilityState={{ checked: on }}
                    style={[styles.rigChip, on && styles.rigChipOn]}>
                    <Text style={[styles.body, on && { color: colors.amberInk, fontWeight: "700" }]}>{r.name}</Text>
                    <Text style={[styles.rigSub, on && { color: colors.amberInk }]}>{r.computed.label}</Text>
                  </Pressable>
                );
              })}
            </ScrollView>
          ) : (
            <Pressable onPress={() => router.push("/profile/rig")}><Text style={styles.link}>Add your rig (camera + scope) so frames get the right scale ›</Text></Pressable>
          )}
        </>
      ) : null}
      {party.status !== "closed" ? (
        <Pressable style={styles.button} testID="open-wizard" onPress={() => router.push({ pathname: "/asiair", params: { party: String(id), name: stack ? stack.name : "Star Party stack", rig: String(joinRig(rigs, rigId) ?? "") } })}>
          <Text style={styles.buttonText}>Upload from ASIAIR</Text>
        </Pressable>
      ) : null}
      <Text style={styles.h}>Leaderboard</Text>
      {data.leaderboard.map((row: any, index: number) => (
        <Text key={row.display_name} style={styles.body}>{index + 1}. {row.display_name} · {row.minutes} min · {row.sub_count} subs</Text>
      ))}
        </>
      )}
      {error ? <Text style={styles.error}>{error}</Text> : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  rigChip: { minHeight: 56, borderRadius: 14, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 12, paddingVertical: 8, justifyContent: "center" },
  rigChipOn: { backgroundColor: colors.amber, borderColor: colors.amber },
  rigSub: { color: colors.muted, fontSize: 12, marginTop: 2 },
  screen: { flex: 1, backgroundColor: colors.bg, padding: 16 },
  kicker: { color: colors.amber, letterSpacing: 1.2, fontSize: 12, fontWeight: "700" },
  title: { color: colors.ink, fontSize: 30, fontWeight: "700", marginBottom: 8 },
  frame: { height: 220, backgroundColor: "#05080d", borderRadius: 12, overflow: "hidden" },
  preview: { width: "100%", height: 220 },
  before: { position: "absolute", left: 0, top: 0, bottom: 0, overflow: "hidden" },
  muted: { color: colors.muted, marginTop: 6 },
  h: { color: colors.ink, fontSize: 18, marginTop: 16, marginBottom: 6 },
  body: { color: colors.ink },
  system: { color: colors.teal },
  card: { paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: colors.line },
  row: { flexDirection: "row", gap: 16, marginTop: 4 },
  input: { backgroundColor: "#0b141e", color: colors.ink, borderColor: colors.line, borderWidth: 1, borderRadius: 10, padding: 12, marginTop: 10 },
  button: { backgroundColor: colors.amber, borderRadius: 999, padding: 12, alignItems: "center", marginVertical: 10 },
  buttonText: { color: colors.amberInk, fontWeight: "700" },
  ghostButton: { borderColor: colors.line, borderWidth: 1, borderRadius: 999, padding: 12, alignItems: "center", marginTop: 10, minHeight: 48, justifyContent: "center" },
  ghostText: { color: colors.teal, fontWeight: "600" },
  link: { color: colors.teal },
  error: { color: colors.rose },
  tabs: { flexDirection: "row", gap: 8, marginBottom: 12 },
  tab: { flex: 1, flexDirection: "row", gap: 6, justifyContent: "center", alignItems: "center", borderWidth: 1, borderColor: colors.line, borderRadius: 999, paddingVertical: 10 },
  tabOn: { backgroundColor: colors.amber, borderColor: colors.amber },
  tabText: { color: colors.ink, fontWeight: "600" },
  tabTextOn: { color: colors.amberInk },
  badge: { minWidth: 20, height: 20, borderRadius: 10, backgroundColor: colors.rose, alignItems: "center", justifyContent: "center", paddingHorizontal: 5 },
  badgeText: { color: "#1b0808", fontSize: 12, fontWeight: "800" },
});
