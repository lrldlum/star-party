// Party chat: members-only feed polled every 3 s (?after=<last id>), a send box with the server's
// length limit, and read receipts. In "stream" mode (default for Live View), messages render like a
// clean livestream feed (name + message text) with moderation revealed only when a message is tapped.
import { useCallback, useEffect, useRef, useState } from "react";
import { FlatList, Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { api } from "./api";
import { colors } from "./theme";
import { chatDraftId } from "./chatDraft";

export type ChatMessage = { id: number; kind: string; body: string; display_name: string; user_id: number | null; created_at: string; deleted: boolean };
const POLL_MS = 3000;

type Props = {
  partyId: string;
  isHost: boolean;
  isMember: boolean;
  onJoin: () => Promise<void>;
  onRead: () => void;
  variant?: "stream" | "full";
};

export function PartyChat({ partyId, isHost, isMember, onJoin, onRead, variant = "stream" }: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [text, setText] = useState("");
  const [max, setMax] = useState(500);
  const [canPost, setCanPost] = useState(true);
  const [error, setError] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const last = useRef(0);
  const listRef = useRef<FlatList<ChatMessage> | null>(null);

  const poll = useCallback(async () => {
    if (!isMember) return;
    try {
      const r = await api(`/api/parties/${partyId}/chat${last.current ? `?after=${last.current}` : ""}`);
      setMax(r.max_length ?? 500);
      setCanPost(r.can_post !== false);
      if (r.messages.length) {
        setMessages((prev) => {
          const seen = new Set(prev.map((m) => m.id));
          return [...prev, ...r.messages.filter((m: ChatMessage) => !seen.has(m.id))];
        });
        last.current = Math.max(last.current, ...r.messages.map((m: ChatMessage) => m.id));
      }
      if (r.unread > 0) {
        await api(`/api/parties/${partyId}/chat/read`, { method: "POST", body: JSON.stringify({ last_id: last.current }) });
      }
      onRead();
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, [partyId, isMember, onRead]);

  useEffect(() => {
    last.current = 0;
    setMessages([]);
    setSelectedId(null);
    poll();
    const t = setInterval(poll, POLL_MS);
    return () => clearInterval(t);
  }, [partyId, isMember]);

  // One send at a time: a quick double tap used to post the same message several times.
  const sendingRef = useRef(false);
  const [sending, setSending] = useState(false);
  // One id per composed message, kept until it is sent: a retap after a failed send / reconnect is the same message.
  const draft = useRef<{ body: string; id: string } | null>(null);
  async function send() {
    const body = text.trim();
    if (!body || sendingRef.current) return;
    sendingRef.current = true;
    setSending(true);
    setError("");
    try {
      draft.current = chatDraftId(draft.current, body);
      await api(`/api/parties/${partyId}/chat`, { method: "POST", body: JSON.stringify({ body, client_id: draft.current.id }) });
      draft.current = null;
      setText("");
      await poll();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  }
  async function act(path: string, method = "POST") {
    try {
      await api(path, { method });
      setSelectedId(null);
      last.current = 0;
      setMessages([]);
      await poll();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (!isMember) {
    return (
      <View style={s.empty} testID="party-chat">
        <Text style={s.muted}>Join the party to chat live.</Text>
        <Pressable style={s.joinBtn} onPress={() => onJoin().catch((e) => setError(e.message))} testID="chat-join">
          <Text style={s.buttonText}>Join the party</Text>
        </Pressable>
        {error ? <Text style={s.error}>{error}</Text> : null}
      </View>
    );
  }

  const over = text.length > max;

  if (variant === "stream") {
    return (
      <View style={s.streamWrap} testID="party-chat">
        <FlatList
          ref={listRef}
          data={messages}
          keyExtractor={(m) => String(m.id)}
          style={s.streamList}
          contentContainerStyle={messages.length === 0 ? s.streamEmptyContent : s.streamContent}
          keyboardShouldPersistTaps="handled"
          onContentSizeChange={() => listRef.current?.scrollToEnd({ animated: true })}
          ListEmptyComponent={<Text style={s.streamEmpty}>Live chat · say hello.</Text>}
          renderItem={({ item: m }) => {
            const canAct = m.kind === "chat" && !m.deleted;
            const showActions = canAct && selectedId === m.id;
            const stamp = new Date(m.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
            return (
              <Pressable
                onPress={() => canAct && setSelectedId((cur) => (cur === m.id ? null : m.id))}
                style={s.streamRow}
              >
                {m.kind === "system" ? (
                  <Text style={s.streamSystem}>{m.body}</Text>
                ) : (
                  <Text style={s.streamLine}>
                    <Text style={s.streamName}>{m.display_name} </Text>
                    <Text style={m.deleted ? s.streamDeleted : s.streamBody}>
                      {m.deleted ? "Removed by host." : m.body}
                    </Text>
                    <Text style={s.streamTime}>  {stamp}</Text>
                  </Text>
                )}
                {showActions ? (
                  <View style={s.modRow}>
                    {isHost ? <Pressable onPress={() => act(`/api/parties/${partyId}/messages/${m.id}`, "DELETE")} hitSlop={6}><Text style={s.modLink}>Delete</Text></Pressable> : null}
                    {isHost && m.user_id ? <Pressable onPress={() => act(`/api/parties/${partyId}/mute/${m.user_id}`)} hitSlop={6}><Text style={s.modLink}>Mute</Text></Pressable> : null}
                    {m.user_id ? <Pressable onPress={() => act(`/api/parties/${partyId}/messages/${m.id}/report`)} hitSlop={6}><Text style={s.modLink}>Report</Text></Pressable> : null}
                  </View>
                ) : null}
              </Pressable>
            );
          }}
        />
        {error ? <Text style={s.streamError}>{error}</Text> : null}
        {canPost ? (
          <View style={s.composer}>
            <TextInput
              style={[s.streamInput, over && { borderColor: colors.rose }]}
              value={text}
              onChangeText={setText}
              placeholder="Message the party…"
              placeholderTextColor={colors.muted}
              returnKeyType="send"
              onSubmitEditing={send}
              maxLength={max + 20}
              testID="chat-input"
            />
            <Pressable
              style={[s.sendPill, (over || !text.trim() || sending) && { opacity: 0.4 }]}
              disabled={over || !text.trim() || sending}
              accessibilityRole="button"
              accessibilityState={{ disabled: over || !text.trim() || sending }}
              onPress={send}
              testID="chat-send"
            >
              <Text style={s.sendText}>Send</Text>
            </Pressable>
          </View>
        ) : (
          <Text style={s.streamClosed}>Chat is closed for you here.</Text>
        )}
      </View>
    );
  }

  return (
    <View testID="party-chat">
      {messages.length === 0 ? <Text style={s.muted}>No messages yet. Say hello.</Text> : null}
      {messages.map((m) => (
        <View key={m.id} style={s.msg}>
          <Text style={s.meta}>{m.kind === "system" ? "Star Party" : m.display_name} · {new Date(m.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</Text>
          <Text style={m.kind === "system" || m.deleted ? s.system : s.body}>{m.deleted ? "Removed by the host." : m.body}</Text>
          {m.kind === "chat" && !m.deleted ? (
            <View style={s.row}>
              {isHost ? <Pressable onPress={() => act(`/api/parties/${partyId}/messages/${m.id}`, "DELETE")}><Text style={s.link}>Delete</Text></Pressable> : null}
              {isHost && m.user_id ? <Pressable onPress={() => act(`/api/parties/${partyId}/mute/${m.user_id}`)}><Text style={s.link}>Mute</Text></Pressable> : null}
              {m.user_id ? <Pressable onPress={() => act(`/api/parties/${partyId}/messages/${m.id}/report`)}><Text style={s.link}>Report</Text></Pressable> : null}
            </View>
          ) : null}
        </View>
      ))}
      {canPost ? (
        <>
          <TextInput style={s.input} value={text} onChangeText={setText} placeholder="Message the party" placeholderTextColor={colors.muted}
            multiline onSubmitEditing={send} testID="chat-input" />
          <View style={s.row}>
            <Text style={[s.meta, over && { color: colors.rose }]}>{text.length}/{max}</Text>
            <Pressable style={[s.button, { flex: 1 }, (over || !text.trim() || sending) && { opacity: 0.4 }]} disabled={over || !text.trim() || sending} accessibilityRole="button" accessibilityState={{ disabled: over || !text.trim() || sending }} onPress={send} testID="chat-send">
              <Text style={s.buttonText}>Send</Text>
            </Pressable>
          </View>
        </>
      ) : <Text style={s.muted}>Chat is closed for you here.</Text>}
      {error ? <Text style={s.error}>{error}</Text> : null}
    </View>
  );
}

const s = StyleSheet.create({
  empty: { flex: 1, padding: 16, justifyContent: "center", alignItems: "center", gap: 10 },
  joinBtn: { backgroundColor: colors.amber, borderRadius: 999, paddingHorizontal: 18, paddingVertical: 10 },
  streamWrap: { flex: 1, backgroundColor: colors.bg },
  streamList: { flex: 1 },
  streamContent: { paddingHorizontal: 12, paddingVertical: 8, gap: 6 },
  streamEmptyContent: { flexGrow: 1, justifyContent: "center", alignItems: "center", padding: 16 },
  streamEmpty: { color: colors.muted, fontSize: 13 },
  streamRow: { paddingVertical: 2 },
  streamLine: { fontSize: 14, lineHeight: 19 },
  streamName: { color: colors.teal, fontWeight: "700" },
  streamBody: { color: colors.ink },
  streamDeleted: { color: colors.muted, fontStyle: "italic" },
  streamTime: { color: colors.muted, fontSize: 11 },
  streamSystem: { color: colors.muted, fontSize: 12, fontStyle: "italic" },
  modRow: { flexDirection: "row", gap: 14, marginTop: 4 },
  modLink: { color: colors.teal, fontSize: 12, fontWeight: "600" },
  streamError: { color: colors.rose, fontSize: 12, paddingHorizontal: 12, paddingBottom: 4 },
  streamClosed: { color: colors.muted, fontSize: 12, padding: 10, textAlign: "center" },
  composer: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderTopWidth: 1,
    borderTopColor: colors.line,
    backgroundColor: colors.bg,
  },
  streamInput: {
    flex: 1,
    backgroundColor: "#0b141e",
    color: colors.ink,
    borderColor: colors.line,
    borderWidth: 1,
    borderRadius: 999,
    paddingHorizontal: 14,
    paddingVertical: 8,
    fontSize: 14,
    minHeight: 38,
  },
  sendPill: {
    backgroundColor: colors.amber,
    borderRadius: 999,
    paddingHorizontal: 16,
    paddingVertical: 9,
    justifyContent: "center",
    alignItems: "center",
  },
  sendText: { color: colors.amberInk, fontWeight: "700", fontSize: 13 },
  msg: { paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: colors.line },
  meta: { color: colors.muted, fontSize: 12 },
  body: { color: colors.ink, marginTop: 2 },
  system: { color: colors.teal, marginTop: 2 },
  row: { flexDirection: "row", gap: 16, marginTop: 4, alignItems: "center" },
  link: { color: colors.teal },
  input: { backgroundColor: "#0b141e", color: colors.ink, borderColor: colors.line, borderWidth: 1, borderRadius: 10, padding: 12, marginTop: 12, minHeight: 44 },
  button: { backgroundColor: colors.amber, borderRadius: 999, padding: 12, alignItems: "center", marginVertical: 10 },
  buttonText: { color: colors.amberInk, fontWeight: "700" },
  muted: { color: colors.muted, marginTop: 6 },
  error: { color: colors.rose, marginTop: 6 },
});
