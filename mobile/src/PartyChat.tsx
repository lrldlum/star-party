// v5 Livestream chat (GDL A4) with zero-desync sync:
//  - live: WS chat/delete events are merged straight into the feed (by server id, ascending, no duplicates);
//  - catch-up: GET /api/parties/{id}/messages?after_id=<last> on mount, on every (re)connect, every 3 s as a safety
//    net, and on foreground / tab-visible return; a full-tail reconcile on reconnect + every 30 s converges deletes;
//  - the POST reply is merged at once, so a send shows immediately and the WS echo / poll can never duplicate it.
// QA P2-M2: auto-scroll only when already near the bottom (80 px) or right after your own send; otherwise a
// "New messages ↓" chip counts what arrived (tap: jump + clear). Tapping / long-pressing old messages never scrolls.
// Moderation: long-press 350 ms -> ActionSheetIOS (iOS) or a small Modal list (Android / web): Report / Mute / Delete.
import { Image as ExpoImage } from "expo-image";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  ActionSheetIOS, AppState, FlatList, Modal, Platform, Pressable, StyleSheet, Text, TextInput, View,
  type NativeScrollEvent, type NativeSyntheticEvent,
} from "react-native";
import { api, ApiError, getServer, getToken, isSameOriginWeb } from "./api";
import { chatDraftId } from "./chatDraft";
import {
  addedSince, applyDelete, isNearBottom, lastId, mergeMessages, nameColor, newMessagesLabel, onNewMessages,
  reconcileTail, showCounter, systemRow, type ChatMessage,
} from "./chatSync";
import { stickChatAlign, visibleChatBody } from "./chatDisplay";
import { membersLabel } from "./liveLayout";
import { shouldPoll } from "./livePoll";
import { isRoomOpen, subscribeParty } from "./partySocket";
import { webProfileName } from "./storage/webProfile";
import { colors, currentAppearance, font, type } from "./theme";
import { useAppearance } from "./Appearance";
import { bg } from "./v5/art";
import { Icon } from "./v5/ui";
import { themedSheet } from "./themedStyles";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

const FEED_MASK = "linear-gradient(to bottom, transparent 0px, black 16px)";

export type { ChatMessage } from "./chatSync";
const POLL_MS = 3000;
const TAIL_MS = 30000;
const TAIL = 100;

type Props = {
  partyId: string;
  isHost: boolean;
  isMember: boolean;
  onJoin: () => Promise<void>;
  onRead: () => void;
  variant?: "stream" | "full";
  myUserId?: number | null;
  hostUserId?: number | null;
  memberCount?: number;
  signedIn?: boolean;
  onSignIn?: () => void;
  /** When set, the signed-out chat shows this sentence and no Sign in button. */
  blockedMessage?: string | null;
  /** Hide the signed-out prompt. The picture already says why. */
  hideSignIn?: boolean;
  isLandscape?: boolean;
  padLeft?: number;
  padRight?: number;
  bottomPad?: number;
  onMore?: () => void;
  topSlot?: ReactNode;
  onComposerFocus?: (focused: boolean) => void;
  /** Called whenever the socket (re)opens or a membership/stack event arrives: the room re-fetches the party. */
  onRoomEvent?: (data: any) => void;
  compact?: boolean;
  placeholder?: string;
};

async function fetchMessages(partyId: string, q: string) {
  return api(`/api/parties/${partyId}/messages${q}`);
}

export function PartyChat({
  partyId, isHost, isMember, onJoin, onRead, variant = "stream", myUserId = null, hostUserId = null, memberCount = 0,
  signedIn = true, onSignIn, blockedMessage = null, hideSignIn = false, isLandscape = false, padLeft = 16, padRight = 16, bottomPad = 0, onMore, topSlot, onComposerFocus, onRoomEvent,
  compact = false, placeholder = "Message the party…",
}: Props) {
  const { resolved } = useAppearance();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [text, setText] = useState("");
  const [max, setMax] = useState(500);
  const [canPost, setCanPost] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [unseen, setUnseen] = useState(0);
  const [sheetFor, setSheetFor] = useState<ChatMessage | null>(null);
  const listRef = useRef<FlatList<ChatMessage> | null>(null);
  const lastRowH = useRef(0);
  const feedH = useRef(0);
  const stickLatest = (animated: boolean) => {
    if (stickChatAlign(lastRowH.current, feedH.current) === "last-start" && msgsRef.current.length) {
      listRef.current?.scrollToIndex({ index: msgsRef.current.length - 1, viewPosition: 0, animated });
      return;
    }
    listRef.current?.scrollToEnd({ animated });
  };
  const msgsRef = useRef<ChatMessage[]>([]);
  const nearBottom = useRef(true);
  const justSent = useRef(false);
  const wantScroll = useRef(false);
  const initial = useRef(true);
  const unseenRef = useRef(0);
  const readUpTo = useRef(0);

  const apply = useCallback((next: (prev: ChatMessage[]) => ChatMessage[]) => {
    const prev = msgsRef.current;
    const merged = next(prev);
    if (merged === prev) return;
    const added = addedSince(prev, merged);
    msgsRef.current = merged;
    setMessages(merged);
    if (initial.current) {
      initial.current = false;
      wantScroll.current = true;
      // rows measure after the first content-size event on web: settle at the newest message once laid out
      setTimeout(() => { if (nearBottom.current) stickLatest(false); }, 120);
      return;
    }
    const d = onNewMessages({ nearBottom: nearBottom.current, justSent: justSent.current, unseen: unseenRef.current }, added, myUserId);
    justSent.current = false;
    if (d.scroll) wantScroll.current = true;
    unseenRef.current = d.unseen;
    setUnseen(d.unseen);
  }, [myUserId]);

  const markRead = useCallback(async () => {
    const top = lastId(msgsRef.current);
    if (!top || top <= readUpTo.current || !nearBottom.current) return;
    readUpTo.current = top;
    try {
      await api(`/api/parties/${partyId}/chat/read`, { method: "POST", body: JSON.stringify({ last_id: top }) });
      onRead();
    } catch { /* next poll retries */ }
  }, [partyId, onRead]);

  const takeMeta = (r: any) => {
    if (typeof r?.max_length === "number") setMax(r.max_length);
    if (typeof r?.can_post === "boolean") setCanPost(r.can_post);
  };

  const catchUp = useCallback(async () => {
    if (!isMember || hideSignIn) return;
    try {
      for (let i = 0; i < 5; i++) {
        const after = lastId(msgsRef.current);
        const r = await fetchMessages(partyId, after ? `?after_id=${after}&limit=200` : `?tail=${TAIL}`);
        takeMeta(r);
        const list: ChatMessage[] = r.messages || [];
        if (!after) apply((prev) => reconcileTail(prev, list, r.deleted_ids || []));
        else apply((prev) => mergeMessages(prev, list, r.deleted_ids || []));
        if (!after || list.length < 200) break;
      }
      setError("");
      void markRead();
    } catch (e) {
      // a network failure shows as "Reconnecting…" in the top bar; only server answers are shown here
      if (!hideSignIn) setError(e instanceof ApiError ? e.message : "");
    }
  }, [partyId, isMember, hideSignIn, apply, markRead]);

  const fullTail = useCallback(async () => {
    if (!isMember) return;
    try {
      const r = await fetchMessages(partyId, `?tail=${TAIL}`);
      takeMeta(r);
      apply((prev) => reconcileTail(prev, r.messages || [], r.deleted_ids || []));
    } catch { /* the 3 s catch-up keeps trying */ }
  }, [partyId, isMember, apply]);

  // Reset when the room or membership changes.
  useEffect(() => {
    msgsRef.current = [];
    setMessages([]);
    initial.current = true;
    unseenRef.current = 0;
    setUnseen(0);
    readUpTo.current = 0;
    if (!isMember) return;
    void catchUp();
    const t1 = setInterval(() => { if (shouldPoll(isRoomOpen(partyId))) void catchUp(); }, POLL_MS);
    const t2 = setInterval(() => { if (shouldPoll(isRoomOpen(partyId))) void fullTail(); }, TAIL_MS);
    const unsub = subscribeParty(partyId, {
      onMessage: (d) => {
        if (d?.type === "chat" && d.message) apply((prev) => mergeMessages(prev, [d.message]));
        else if (d?.type === "delete" && typeof d.id === "number") apply((prev) => applyDelete(prev, d.id));
        if (d?.type === "chat" || d?.type === "delete") void markRead();
        onRoomEvent?.(d);
      },
      onOpen: () => { void catchUp(); void fullTail(); onRoomEvent?.({ type: "open" }); },
      onClose: () => { void catchUp(); void fullTail(); },
    }, { url: getServer, token: getToken, cookieSession: isSameOriginWeb() && !webProfileName() });
    const sub = AppState.addEventListener("change", (st) => { if (st === "active") { void catchUp(); void fullTail(); } });
    return () => { clearInterval(t1); clearInterval(t2); unsub(); sub.remove(); };
  }, [partyId, isMember]);

  // One send at a time: a quick double tap used to post the same message several times.
  const sendingRef = useRef(false);
  const [sending, setSending] = useState(false);
  // One id per composed message, kept until it is sent: a retap after a failed send / reconnect is the same message.
  const draft = useRef<{ body: string; id: string } | null>(null);
  async function send() {
    const body = text.trim();
    if (!body || sendingRef.current || body.length > max) return;
    sendingRef.current = true;
    setSending(true);
    setError("");
    try {
      draft.current = chatDraftId(draft.current, body);
      const m = await api(`/api/parties/${partyId}/chat`, { method: "POST", body: JSON.stringify({ body, client_id: draft.current.id }) });
      draft.current = null;
      setText("");
      justSent.current = true;
      if (m && typeof m.id === "number") apply((prev) => mergeMessages(prev, [m]));
      else void catchUp();
      // Even when the echo was already in the list, your own send always brings you to the bottom.
      wantScroll.current = true;
      stickLatest(true);
      unseenRef.current = 0;
      setUnseen(0);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  }

  async function act(m: ChatMessage, what: "report" | "mute" | "delete") {
    try {
      if (what === "delete") {
        await api(`/api/parties/${partyId}/messages/${m.id}`, { method: "DELETE" });
        apply((prev) => applyDelete(prev, m.id));
      } else if (what === "mute") {
        await api(`/api/parties/${partyId}/mute/${m.user_id}`, { method: "POST" });
        void catchUp();
      } else {
        await api(`/api/parties/${partyId}/messages/${m.id}/report`, { method: "POST" });
        setNotice("Reported to the host. Thanks.");
        setTimeout(() => setNotice(""), 4000);
      }
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function openActions(m: ChatMessage) {
    if (m.kind !== "chat" || m.deleted) return;
    const options: { label: string; run: () => void; destructive?: boolean }[] = [];
    if (m.user_id && m.user_id !== myUserId) options.push({ label: "Report", run: () => act(m, "report") });
    if (isHost && m.user_id && m.user_id !== hostUserId) options.push({ label: `Mute ${m.display_name}`, run: () => act(m, "mute") });
    if (isHost) options.push({ label: "Delete message", run: () => act(m, "delete"), destructive: true });
    if (!options.length) return;
    const title = `${m.display_name} · ${new Date(m.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
    if (Platform.OS === "ios") {
      const labels = [...options.map((o) => o.label), "Cancel"];
      ActionSheetIOS.showActionSheetWithOptions(
        { title, options: labels, cancelButtonIndex: labels.length - 1, destructiveButtonIndex: options.findIndex((o) => o.destructive) },
        (i) => { if (i < options.length) options[i].run(); },
      );
    } else {
      setSheetFor(m);
    }
  }

  const onScroll = (e: NativeSyntheticEvent<NativeScrollEvent>) => {
    const { contentOffset, contentSize, layoutMeasurement } = e.nativeEvent;
    nearBottom.current = isNearBottom({ contentHeight: contentSize.height, layoutHeight: layoutMeasurement.height, offsetY: contentOffset.y });
    if (nearBottom.current && unseenRef.current) { unseenRef.current = 0; setUnseen(0); void markRead(); }
  };
  const jumpToBottom = () => {
    stickLatest(true);
    nearBottom.current = true;
    unseenRef.current = 0;
    setUnseen(0);
    void markRead();
  };

  const header = (
    <View style={[s.header, { paddingLeft: padLeft, paddingRight: padRight }]}>
      <Text style={s.headerLabel}>LIVE CHAT</Text>
      <View style={{ flex: 1 }} />
      <Icon name="users" size={15} color={colors.ink2} />
      <Text style={s.headerMembers} testID="chat-members">{membersLabel(memberCount)}</Text>
      {isLandscape && onMore ? (
        <Pressable onPress={onMore} style={s.moreCircle} accessibilityRole="button" accessibilityLabel="Party tools and details" testID="chat-more" hitSlop={6}>
          <Icon name="more" size={16} color={colors.ink} />
        </Pressable>
      ) : null}
    </View>
  );

  if (variant === "stream" && !isMember) {
    return (
      <View style={s.pane} testID="party-chat">
        {resolved === "light" ? null : <ExpoImage source={bg.app} contentFit="cover" contentPosition="bottom" style={StyleSheet.absoluteFill} pointerEvents="none" />}
        {topSlot}
        {header}
        <View style={s.empty}>
          {hideSignIn ? null : (
            <>
              <Text style={s.emptyText}>{blockedMessage ? blockedMessage : signedIn ? "Join the party to chat live." : "Sign in to join the party and chat live."}</Text>
              {blockedMessage ? null : (
                <Pressable style={s.joinBtn} onPress={() => (signedIn ? onJoin().catch((e) => setError(e.message)) : onSignIn?.())} testID={signedIn ? "chat-join" : "chat-signin"} accessibilityRole="button">
                  <Text style={s.joinText}>{signedIn ? "Join the party" : "Sign in"}</Text>
                </Pressable>
              )}
            </>
          )}
          {hideSignIn || !error ? null : <Text style={s.error}>{error}</Text>}
        </View>
      </View>
    );
  }

  const over = text.length > max;
  const disabled = over || !text.trim() || sending;

  return (
    <View style={s.pane} testID="party-chat">
      {resolved === "light" ? null : <ExpoImage source={bg.app} contentFit="cover" contentPosition="bottom" style={StyleSheet.absoluteFill} pointerEvents="none" />}
      {topSlot}
      {header}
      {/* CDS 75b2656 must-fix 9: the feed is clipped to its own box 8 pt below the header, and a row scrolled past
          the top fades out over 16 pt instead of sitting half-cut under LIVE CHAT. */}
      <View
        style={[s.feedBox, Platform.OS === "web" ? ({ WebkitMaskImage: FEED_MASK, maskImage: FEED_MASK } as any) : null]}
        onLayout={(event) => { feedH.current = event.nativeEvent.layout.height; }}
      >
        <FlatList
          ref={listRef}
          data={messages}
          keyExtractor={(m) => String(m.id)}
          style={s.list}
          contentContainerStyle={messages.length === 0 ? s.emptyContent : { paddingTop: 10, paddingBottom: 10, paddingLeft: padLeft, paddingRight: padRight, gap: 9 }}
          keyboardShouldPersistTaps="handled"
          onScroll={onScroll}
          scrollEventThrottle={32}
          maintainVisibleContentPosition={{ minIndexForVisible: 0 }}
          initialNumToRender={40}
          onLayout={() => { if (nearBottom.current) stickLatest(false); }}
          onContentSizeChange={() => {
            // Stick to the newest message while the reader is at the bottom (the list also grows in render batches
            // and as rows measure), or right after a send / the first load. Scrolled up: keep the position (P2-M2).
            if (wantScroll.current || nearBottom.current) {
              const animated = !wantScroll.current && !initial.current;
              wantScroll.current = false;
              stickLatest(animated);
            }
          }}
          onScrollToIndexFailed={() => { listRef.current?.scrollToEnd({ animated: false }); }}
          ListEmptyComponent={<Text style={s.emptyText}>Live chat · say hello.</Text>}
          renderItem={({ item: m, index }) => (
            <View onLayout={index === messages.length - 1 ? (event) => { lastRowH.current = event.nativeEvent.layout.height; } : undefined}>
              <Row m={m} hostUserId={hostUserId} onLongPress={() => openActions(m)} />
            </View>
          )}
          testID="chat-list"
        />
        {Platform.OS !== "web" ? <View pointerEvents="none" style={s.feedFade}>{[0.9, 0.6, 0.3].map((o) => <View key={o} style={{ flex: 1, backgroundColor: colors.bg, opacity: o }} />)}</View> : null}
        {unseen > 0 ? (
          <Pressable onPress={jumpToBottom} style={s.newChip} accessibilityRole="button" testID="chat-new-messages">
            <Text style={s.newChipText}>{newMessagesLabel(unseen)}</Text>
          </Pressable>
        ) : null}
      </View>
      {hideSignIn || !error ? null : <Text style={[s.error, { paddingHorizontal: padLeft }]} numberOfLines={2}>{error}</Text>}
      {notice ? <Text style={[s.notice, { paddingHorizontal: padLeft }]}>{notice}</Text> : null}
      {canPost ? (
        <View style={[s.composer, compact && s.composerCompact, { paddingLeft: compact ? 8 : isLandscape ? 14 : 12, paddingRight: compact ? 8 : isLandscape ? Math.max(12, padRight) : 12, paddingBottom: (compact ? 6 : 8) + bottomPad }]} testID="chat-composer">
          <TextInput
            style={[s.input, compact && s.inputCompact, over && { borderColor: colors.err }]}
            value={text}
            onChangeText={setText}
            placeholder={placeholder}
            placeholderTextColor={colors.ink3}
            returnKeyType="send"
            onSubmitEditing={send}
            blurOnSubmit={false}
            maxLength={max + 20}
            onFocus={() => onComposerFocus?.(true)}
            onBlur={() => onComposerFocus?.(false)}
            testID="chat-input"
          />
          {showCounter(text.length, max) ? <Text style={[s.counter, over && { color: colors.err }]}>{max - text.length}</Text> : null}
          <Pressable
            style={[s.send, compact && s.sendCompact, disabled && s.sendOff]}
            disabled={disabled}
            accessibilityRole="button"
            accessibilityLabel="Send"
            accessibilityState={{ disabled }}
            onPress={send}
            testID="chat-send"
          >
            <Icon name="up" size={19} color={disabled ? colors.ink3 : colors.priInk} />
          </Pressable>
        </View>
      ) : (
        <Text style={[s.closed, { paddingBottom: 10 + bottomPad }]}>Chat is closed for you here.</Text>
      )}
      <Modal visible={!!sheetFor} transparent animationType="fade" onRequestClose={() => setSheetFor(null)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <Pressable style={s.sheetBackdrop} onPress={() => setSheetFor(null)} testID="chat-actions-backdrop">
          {sheetFor ? (
            <View style={s.sheet} testID="chat-actions">
              <Text style={s.sheetTitle}>{sheetFor.display_name} · {new Date(sheetFor.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</Text>
              {sheetFor.user_id && sheetFor.user_id !== myUserId ? <SheetBtn label="Report" onPress={() => { const m = sheetFor; setSheetFor(null); void act(m, "report"); }} /> : null}
              {isHost && sheetFor.user_id && sheetFor.user_id !== hostUserId ? <SheetBtn label={`Mute ${sheetFor.display_name}`} onPress={() => { const m = sheetFor; setSheetFor(null); void act(m, "mute"); }} /> : null}
              {isHost ? <SheetBtn label="Delete message" danger onPress={() => { const m = sheetFor; setSheetFor(null); void act(m, "delete"); }} /> : null}
              <SheetBtn label="Cancel" onPress={() => setSheetFor(null)} />
            </View>
          ) : null}
        </Pressable>
      </Modal>
    </View>
  );
}

function SheetBtn({ label, onPress, danger }: { label: string; onPress: () => void; danger?: boolean }) {
  return (
    <Pressable onPress={onPress} style={({ pressed }) => [s.sheetBtn, pressed && { backgroundColor: colors.surf3 }]} accessibilityRole="button" testID={`chat-action-${label.split(" ")[0].toLowerCase()}`}>
      <Text style={[s.sheetBtnText, danger && { color: colors.err }]}>{label}</Text>
    </Pressable>
  );
}

function chatStamp(iso?: string): string {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "";
  return new Date(t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function Row({ m, hostUserId, onLongPress }: { m: ChatMessage; hostUserId: number | null; onLongPress: () => void }) {
  const appearance = currentAppearance();
  if (m.kind === "system") {
    const r = systemRow(m.body);
    return (
      <View style={s.sysRow} testID="chat-system-row">
        <Icon name={r.icon} size={14} color={colors.acc} style={{ marginTop: 1.5 }} />
        <Text style={s.sysText} testID="chat-system-body">
          {r.lead ? <Text style={s.sysLead}>{r.lead}</Text> : null}
          {visibleChatBody(r.rest)}
        </Text>
      </View>
    );
  }
  const host = m.user_id != null && m.user_id === hostUserId;
  const stamp = chatStamp(m.created_at);
  return (
    <Pressable
      onLongPress={onLongPress}
      delayLongPress={350}
      style={({ pressed }) => [pressed && { transform: [{ scale: 0.98 }] }]}
      testID={`chat-msg-${m.id}`}
    >
      <View style={s.msgRow}>
        {host ? <View style={s.hostBadge} testID="chat-host-badge"><Text style={s.hostBadgeText}>HOST</Text></View> : null}
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={s.line}>
            <Text style={[s.name, { color: nameColor(m.user_id, host, appearance) }]}>{m.display_name} </Text>
            <Text style={m.deleted ? s.deleted : undefined}>{m.deleted ? "Removed by the host." : visibleChatBody(m.body)}</Text>
          </Text>
          {stamp ? <Text style={s.stamp} testID={`chat-time-${m.id}`}>{stamp}</Text> : null}
        </View>
      </View>
    </Pressable>
  );
}

const s = themedSheet(() => ({
  pane: { flex: 1, backgroundColor: colors.bg, overflow: "hidden" },
  header: { height: 34, flexDirection: "row", alignItems: "center", gap: 6 },
  headerLabel: { ...type.label, fontSize: 12, lineHeight: 16, color: colors.ink },
  headerMembers: { color: colors.ink2, fontSize: 12.5, fontFamily: font.sb },
  moreCircle: { width: 30, height: 30, borderRadius: 15, backgroundColor: colors.glass, borderWidth: 1, borderColor: colors.hair, alignItems: "center", justifyContent: "center", marginLeft: 6 },
  list: { flex: 1 },
  feedBox: { flex: 1, marginTop: 8, overflow: "hidden" },
  feedFade: { position: "absolute", left: 0, right: 0, top: 0, height: 16 },
  emptyContent: { flexGrow: 1, justifyContent: "center", alignItems: "center", padding: 16 },
  empty: { flex: 1, padding: 16, justifyContent: "center", alignItems: "center", gap: 12 },
  emptyText: { ...type.t2, color: colors.ink2, textAlign: "center" },
  joinBtn: { height: 44, borderRadius: 22, backgroundColor: colors.pri, paddingHorizontal: 22, alignItems: "center", justifyContent: "center" },
  joinText: { color: colors.priInk, fontSize: 15, fontFamily: font.b },
  msgRow: { flexDirection: "row", alignItems: "flex-start" },
  line: { flex: 1, fontSize: 15, lineHeight: 20, fontFamily: font.r, color: colors.ink },
  name: { fontFamily: font.b },
  hostBadge: { borderWidth: 1, borderColor: colors.pri, borderRadius: 4, paddingHorizontal: 4, height: 15, justifyContent: "center", marginRight: 5, marginTop: 2.5, backgroundColor: colors.surf3 },
  hostBadgeText: { color: colors.ink, fontSize: 12, lineHeight: 16, fontFamily: font.xb, letterSpacing: 0.4 },
  stamp: { color: colors.ink3, fontSize: 11, lineHeight: 14, fontFamily: font.m, marginTop: 2 },
  deleted: { fontStyle: "italic", color: colors.ink3 },
  sysRow: { flexDirection: "row", gap: 6, alignItems: "flex-start" },
  sysText: { flex: 1, flexShrink: 1, fontSize: 12.5, lineHeight: 17, fontFamily: font.m, color: colors.ink3 },
  sysLead: { color: colors.acc, fontFamily: font.sb },
  newChip: { position: "absolute", bottom: 8, alignSelf: "center", height: 28, borderRadius: 14, backgroundColor: colors.acc, paddingHorizontal: 14, justifyContent: "center",
    shadowColor: "#000", shadowOpacity: 0.4, shadowRadius: 8, shadowOffset: { width: 0, height: 4 } },
  newChipText: { color: colors.priInk, fontSize: 12.5, fontFamily: font.b },
  error: { color: colors.err, fontSize: 12, fontFamily: font.sb, paddingBottom: 4 },
  notice: { color: colors.acc, fontSize: 12, fontFamily: font.sb, paddingBottom: 4 },
  closed: { color: colors.ink3, fontSize: 12, fontFamily: font.r, paddingTop: 10, textAlign: "center", backgroundColor: colors.composer },
  composer: { flexDirection: "row", alignItems: "center", gap: 8, paddingTop: 8, backgroundColor: colors.composer, borderTopWidth: 1, borderTopColor: colors.line },
  composerCompact: { gap: 6, paddingTop: 6 },
  input: { flex: 1, minWidth: 0, height: 40, borderRadius: 20, backgroundColor: colors.surf, borderWidth: 1, borderColor: colors.line2, color: colors.ink,
    fontSize: 15, fontFamily: font.r, paddingHorizontal: 14 },
  inputCompact: { height: 32, borderRadius: 16, fontSize: 12, paddingHorizontal: 10 },
  counter: { color: colors.ink3, fontSize: 12, fontFamily: font.sb, flexShrink: 0 },
  send: { width: 44, height: 44, minWidth: 44, minHeight: 44, borderRadius: 22, backgroundColor: colors.pri, alignItems: "center", justifyContent: "center", flexShrink: 0 },
  sendCompact: { width: 32, height: 32, minWidth: 32, minHeight: 32, borderRadius: 16 },
  sendOff: { backgroundColor: colors.surf3 },
  sheetBackdrop: { flex: 1, backgroundColor: colors.backdrop, justifyContent: "flex-end", alignItems: "center", padding: 12 },
  sheet: { width: "100%", maxWidth: 420, backgroundColor: colors.sheet, borderRadius: 18, borderWidth: 1, borderColor: colors.line2, padding: 8, marginBottom: 12 },
  sheetTitle: { color: colors.ink3, fontSize: 12.5, fontFamily: font.sb, textAlign: "center", paddingVertical: 10 },
  sheetBtn: { height: 50, borderRadius: 12, alignItems: "center", justifyContent: "center" },
  sheetBtnText: { color: colors.ink, fontSize: 16, fontFamily: font.sb },
}));
