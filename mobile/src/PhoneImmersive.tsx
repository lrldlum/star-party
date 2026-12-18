// Full-screen phone Live View: the stack fills the screen (contain), with zoom, status, and chat.
import { useState } from "react";
import { Image, Pressable, Text, TextInput, View } from "react-native";
import { LiveTabs } from "./DashboardPanel";
import { font } from "./theme";

const T = { canvas: "#07111B", surface: "rgba(16,35,48,0.88)", teal: "#22D3D8", ink: "#F2F6FC", muted: "#A8B7CA", live: "#EF4444" };

export type PhoneChatMessage = { id: string; name: string; body: string; time?: string };

export function PhoneImmersive({
  imageUrl, target, liveTime, integration, messages, expanded,
}: {
  imageUrl: string;
  target: string;
  liveTime: string;
  integration: string;
  messages: PhoneChatMessage[];
  expanded: boolean;
}) {
  const [open, setOpen] = useState(expanded);
  const [mode, setMode] = useState<"fit" | "native" | "zoom">("fit");
  const [scale, setScale] = useState(1);
  const [draft, setDraft] = useState("");
  const [thread, setThread] = useState(messages);
  const shown = mode === "native" ? 1 : scale;
  function zoomBy(factor: number) {
    setMode("zoom");
    setScale((value) => Math.max(1, Math.min(8, value * factor)));
  }
  return (
    <View style={{ flex: 1, height: "100%", backgroundColor: T.canvas }} testID="phone-immersive">
      <View style={{ flex: 1, minHeight: 0, overflow: "hidden", justifyContent: "center" }}>
        <Image
          source={{ uri: imageUrl }}
          resizeMode="contain"
          style={{ width: "100%", height: "100%", transform: [{ scale: shown }] }}
          testID="phone-immersive-image"
        />
        <View style={{ position: "absolute", top: 12, left: 12, right: 12, flexDirection: "row", gap: 8, alignItems: "center", backgroundColor: T.surface, borderRadius: 12, borderWidth: 1, borderColor: T.teal, padding: 10 }}>
          <Text style={{ backgroundColor: T.live, color: T.ink, fontFamily: font.b, fontSize: 13, paddingHorizontal: 8, paddingVertical: 4, borderRadius: 4, overflow: "hidden" }}>LIVE</Text>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={{ color: T.ink, fontFamily: font.b, fontSize: 17 }} numberOfLines={1}>{target}</Text>
            <Text style={{ color: T.muted, fontFamily: font.r, fontSize: 15 }} numberOfLines={1}>{liveTime} · {integration}</Text>
          </View>
        </View>
        <View style={{ position: "absolute", left: 12, bottom: 12, flexDirection: "row", gap: 6 }}>
          <ZoomButton label="Fit" pressed={mode === "fit"} onPress={() => { setMode("fit"); setScale(1); }} />
          <ZoomButton label="1:1" pressed={mode === "native"} onPress={() => { setMode("native"); setScale(1); }} />
          <ZoomButton label="+" onPress={() => zoomBy(1.25)} />
          <ZoomButton label="−" onPress={() => zoomBy(0.8)} />
        </View>
      </View>
      <View style={{ gap: 8, padding: 8 }}>
        {open ? (
          <View testID="phone-chat" style={{ backgroundColor: T.surface, borderWidth: 1, borderColor: T.teal, borderRadius: 12, padding: 10, gap: 8, maxHeight: 220 }}>
            {thread.map((message) => (
              <View key={message.id}>
                <Text style={{ color: T.ink, fontFamily: font.sb, fontSize: 15 }}>{message.name} {message.time ? <Text style={{ color: T.muted }}>{message.time}</Text> : null}</Text>
                <Text style={{ color: T.ink, fontFamily: font.r, fontSize: 15 }}>{message.body}</Text>
              </View>
            ))}
            <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
              <TextInput
                value={draft}
                onChangeText={setDraft}
                placeholder="Type a message..."
                placeholderTextColor={T.muted}
                style={{ flex: 1, minHeight: 44, borderWidth: 1, borderColor: T.teal, borderRadius: 22, color: T.ink, fontSize: 16, paddingHorizontal: 14 }}
                testID="phone-chat-input"
              />
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Send"
                testID="phone-chat-send"
                onPress={() => {
                  const body = draft.trim();
                  if (!body) return;
                  setThread((rows) => [...rows, { id: String(rows.length + 1), name: "You", body }]);
                  setDraft("");
                }}
                style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: T.teal, alignItems: "center", justifyContent: "center" }}
              >
                <Text style={{ color: T.canvas, fontFamily: font.b, fontSize: 16 }}>↑</Text>
              </Pressable>
            </View>
          </View>
        ) : null}
        <Pressable onPress={() => setOpen((value) => !value)} style={{ minHeight: 44, alignSelf: "flex-end", justifyContent: "center", paddingHorizontal: 14, borderWidth: 1, borderColor: T.teal, borderRadius: 22, backgroundColor: "rgba(7,17,27,0.72)" }} testID="live-chat-expand">
          <Text style={{ color: T.ink, fontSize: 15 }}>{open ? "Hide chat" : "Chat"}</Text>
        </Pressable>
        <LiveTabs tab="frames" onChange={() => {}} />
      </View>
    </View>
  );
}

function ZoomButton({ label, onPress, pressed }: { label: string; onPress: () => void; pressed?: boolean }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={label} style={{ minWidth: 44, minHeight: 44, paddingHorizontal: 10, borderRadius: 8, borderWidth: 1, borderColor: T.teal, backgroundColor: pressed ? T.teal : "rgba(7,17,27,0.72)", alignItems: "center", justifyContent: "center" }}>
      <Text style={{ color: pressed ? T.canvas : T.ink, fontFamily: font.sb, fontSize: 15 }}>{label}</Text>
    </Pressable>
  );
}
