// Phone Frames / Live View. The stack fills the stage (contain) and chat is the party's real PartyChat.
import { useState, type ReactNode } from "react";
import { Pressable, Text, View } from "react-native";
import { CrossfadeStackImage } from "./CrossfadeStackImage";
import { LiveTabs } from "./DashboardPanel";
import { font } from "./theme";
import { RejectedFramesList } from "./RejectedFrames";
import type { RejectionNotice } from "./rejectReasons";

const T = { canvas: "#07111B", surface: "rgba(16,35,48,0.88)", teal: "#22D3D8", ink: "#F2F6FC", muted: "#A8B7CA", live: "#EF4444" };

export function PhoneImmersive({
  imageUrl, target, liveTime, integration, chat, expanded = false, onExpandedChange, tab = "frames", onTabChange, rejected,
}: {
  imageUrl?: string | null;
  target: string;
  liveTime: string;
  integration: string;
  chat: ReactNode;
  rejected?: RejectionNotice[];
  expanded?: boolean;
  onExpandedChange?: (open: boolean) => void;
  tab?: "dashboard" | "frames" | "timeline";
  onTabChange?: (tab: "dashboard" | "frames" | "timeline") => void;
}) {
  const [mode, setMode] = useState<"fit" | "native" | "zoom">("fit");
  const [scale, setScale] = useState(1);
  const shown = mode === "native" ? 1 : scale;
  function zoomBy(factor: number) {
    setMode("zoom");
    setScale((value) => Math.max(1, Math.min(8, Number((value * factor).toFixed(2)))));
  }
  return (
    <View style={{ flex: 1, height: "100%", backgroundColor: T.canvas }} testID="phone-immersive">
      <View style={{ flex: 1, minHeight: 0, overflow: "hidden", justifyContent: "center" }}>
        {imageUrl ? (
          <CrossfadeStackImage
            uri={imageUrl}
            resizeMode="contain"
            style={{ width: "100%", height: "100%", transform: [{ scale: shown }] }}
            testID="phone-immersive-image"
          />
        ) : (
          <Text style={{ color: T.muted, textAlign: "center", fontFamily: font.r, fontSize: 16 }}>Waiting for the first preview.</Text>
        )}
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
        <RejectedFramesList rows={rejected} />
        {expanded ? <View style={{ maxHeight: 360, minHeight: 280 }} testID="phone-chat">{chat}</View> : null}
        <Pressable
          onPress={() => onExpandedChange?.(!expanded)}
          style={{ minHeight: 44, alignSelf: "flex-end", justifyContent: "center", paddingHorizontal: 14, borderWidth: 1, borderColor: T.teal, borderRadius: 22, backgroundColor: "rgba(7,17,27,0.72)" }}
          testID="live-chat-expand"
        >
          <Text style={{ color: T.ink, fontSize: 15 }}>{expanded ? "Hide chat" : "Chat"}</Text>
        </Pressable>
        <LiveTabs tab={tab} onChange={(next) => onTabChange?.(next)} />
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
