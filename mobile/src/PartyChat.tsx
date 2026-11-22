// Party chat tab: members-only feed polled every 3 s (?after=<last id>), a send box with the server's
// length limit, and read receipts so the Chat tab badge clears. Host moderation stays on each message.
import { useCallback, useEffect, useRef, useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { api } from "./api";
import { colors } from "./theme";
import { chatDraftId } from "./chatDraft";

export type ChatMessage = { id: number; kind: string; body: string; display_name: string; user_id: number | null; created_at: string; deleted: boolean };
const POLL_MS = 3000;

export function PartyChat({ partyId, isHost, isMember, onJoin, onRead }: { partyId: string; isHost: boolean; isMember: boolean; onJoin: () => Promise<void>; onRead: () => void }) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [text, setText] = useState("");
  const [max, setMax] = useState(500);
  const [canPost, setCanPost] = useState(true);
  const [error, setError] = useState("");
  const last = useRef(0);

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
      last.current = 0;
      setMessages([]);
      await poll();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (!isMember) {
    return (
      <View style={s.empty}>
        <Text style={s.muted}>The chat is for party members. Join to read and post.</Text>
        <Pressable style={s.button} onPress={() => onJoin().catch((e) => setError(e.message))} testID="chat-join"><Text style={s.buttonText}>Join the party</Text></Pressable>
        {error ? <Text style={s.error}>{error}</Text> : null}
      </View>
    );
  }
  const over = text.length > max;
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
  empty: { paddingVertical: 12 },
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
