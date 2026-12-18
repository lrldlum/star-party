import { useState } from "react";
import { createRoot } from "react-dom/client";
import { Image, Pressable, Text, View } from "react-native";
import { DashboardPanel, LiveTabs } from "../src/DashboardPanel";
import { PhoneTabBar } from "../src/PhoneTabBar";
import { api } from "../src/api";

const screen = () => (globalThis as { __STARPARTY_PHONE_SCREEN?: string }).__STARPARTY_PHONE_SCREEN || "dashboard";
const picture = () => (globalThis as { __STARPARTY_IMAGE?: string }).__STARPARTY_IMAGE || "";

function Immersive({ expanded }: { expanded: boolean }) {
  const [open, setOpen] = useState(expanded);
  return (
    <View style={{ flex: 1, height: "100%", backgroundColor: "#07111B" }} testID="phone-immersive">
      <Image source={{ uri: picture() }} style={{ position: "absolute", top: 0, left: 0, right: 0, bottom: open ? 220 : 120 }} resizeMode="contain" />
      <View style={{ position: "absolute", top: 54, left: 16 }}>
        <Text style={{ backgroundColor: "#EF4444", color: "#F2F6FC", fontWeight: "800", paddingHorizontal: 10, paddingVertical: 6 }}>LIVE</Text>
      </View>
      <View style={{ position: "absolute", left: 8, right: 8, bottom: 8, gap: 8 }}>
        {open ? (
          <View testID="phone-chat" style={{ backgroundColor: "#102330", borderWidth: 1, borderColor: "#22D3D8", borderRadius: 12, padding: 12, gap: 8 }}>
            <Text style={{ color: "#F2F6FC", fontSize: 16 }}>North pier</Text>
            <Text style={{ color: "#A8B7CA", fontSize: 15 }}>First light is in.</Text>
          </View>
        ) : null}
        <Pressable onPress={() => setOpen((value) => !value)} style={{ minHeight: 44, alignSelf: "flex-end", justifyContent: "center", paddingHorizontal: 14, borderWidth: 1, borderColor: "#22D3D8", borderRadius: 22 }}>
          <Text style={{ color: "#F2F6FC", fontSize: 15 }}>{open ? "Hide chat" : "Chat"}</Text>
        </Pressable>
        <LiveTabs tab="frames" onChange={() => {}} />
      </View>
    </View>
  );
}

function App() {
  const mode = screen();
  const [payload, setPayload] = useState<any>(null);
  if (!payload) {
    api("/api/parties/1/telemetry").then(setPayload);
    return <View style={{ flex: 1, backgroundColor: "#07111B" }} />;
  }
  if (mode === "nav") {
    return (
      <View style={{ flex: 1, backgroundColor: "#07111B" }}>
        <View style={{ flex: 1 }} />
        <PhoneTabBar />
      </View>
    );
  }
  if (mode === "immersive" || mode === "chat") {
    return <Immersive expanded={mode === "chat"} />;
  }
  return (
    <View style={{ backgroundColor: "#07111B", minHeight: "100%" }}>
      <DashboardPanel
        payload={payload}
        role={mode === "guest" ? "joiner" : "host"}
        partyId="1"
        imageUrl={picture()}
        liveTime={new Date(Date.now() - 2.8 * 3600 * 1000).toISOString()}
        live
        onOpenFrames={() => {}}
      />
    </View>
  );
}

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(<App />);
}
