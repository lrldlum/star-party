import { useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { Text, View } from "react-native";
import { DashboardPanel } from "../src/DashboardPanel";
import { PhoneImmersive } from "../src/PhoneImmersive";
import { PhoneTabBar } from "../src/PhoneTabBar";
import { api } from "../src/api";
import { font } from "../src/theme";

const screen = () => (globalThis as { __STARPARTY_PHONE_SCREEN?: string }).__STARPARTY_PHONE_SCREEN || "dashboard";
const picture = () => (globalThis as { __STARPARTY_IMAGE?: string }).__STARPARTY_IMAGE || "";

function HomeScreen() {
  return (
    <View style={{ flex: 1, backgroundColor: "#07111B", padding: 16, gap: 12 }} testID="phone-home">
      <Text style={{ color: "#A8B7CA", fontFamily: font.sb, fontSize: 13 }}>TONIGHT</Text>
      <Text style={{ color: "#F2F6FC", fontFamily: font.b, fontSize: 28 }}>Star Party</Text>
      <View style={{ backgroundColor: "#102330", borderRadius: 12, borderWidth: 1, borderColor: "rgba(34,211,216,0.55)", padding: 14, gap: 6 }}>
        <Text style={{ color: "#EF4444", fontFamily: font.b, fontSize: 13 }}>LIVE</Text>
        <Text style={{ color: "#F2F6FC", fontFamily: font.b, fontSize: 20 }}>NGC 2244</Text>
        <Text style={{ color: "#A8B7CA", fontFamily: font.r, fontSize: 15 }}>Resume the live session · 4 active rigs · 1.9 hr</Text>
      </View>
      <View style={{ flexDirection: "row", gap: 8 }}>
        <View style={{ flex: 1, backgroundColor: "#102330", borderRadius: 12, padding: 12 }}><Text style={{ color: "#F2F6FC", fontSize: 16 }}>Parties</Text></View>
        <View style={{ flex: 1, backgroundColor: "#102330", borderRadius: 12, padding: 12 }}><Text style={{ color: "#F2F6FC", fontSize: 16 }}>Equipment</Text></View>
      </View>
    </View>
  );
}

function Shell({ children }: { children: ReactNode }) {
  return (
    <View style={{ flex: 1, height: "100%", backgroundColor: "#07111B" }}>
      <View style={{ flex: 1, minHeight: 0, overflow: "hidden" }}>{children}</View>
      <PhoneTabBar />
    </View>
  );
}

function App() {
  const mode = screen();
  const [payload, setPayload] = useState<any>(null);
  if (mode === "nav" || mode === "more") {
    return (
      <Shell>
        <HomeScreen />
      </Shell>
    );
  }
  if (!payload) {
    api("/api/parties/1/telemetry").then(setPayload);
    return <View style={{ flex: 1, backgroundColor: "#07111B" }} />;
  }
  if (mode === "immersive" || mode === "chat") {
    return (
      <PhoneImmersive
        imageUrl={picture()}
        target="NGC 2244"
        liveTime="2h 48m"
        integration="1.9 hr"
        expanded={mode === "chat"}
        messages={[
          { id: "1", name: "North pier", body: "First light is in.", time: "3:14 PM" },
          { id: "2", name: "East pier", body: "Ha frame is uploading.", time: "3:16 PM" },
        ]}
      />
    );
  }
  return (
    <Shell>
      <View style={{ backgroundColor: "#07111B" }}>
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
    </Shell>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<App />);
