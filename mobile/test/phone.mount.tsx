// Renders the real phone screens for capture. Home is Tonight plus the tab bar _layout mounts.
// The live dashboard, goals and Frames view are PartyRoom from app/party/[id].tsx.
import { useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { View } from "react-native";
import Tonight from "../app/(tabs)/tonight";
import PartyRoom from "../app/party/[id]";
import PartyList from "../app/party/index";
import JoinParty from "../app/party/join";
import LibraryScreen from "../app/library";
import { PhoneEquipment } from "../src/PhoneEquipment";
import { PhoneTabBar } from "../src/PhoneTabBar";

const screen = () => (globalThis as { __STARPARTY_PHONE_SCREEN?: string }).__STARPARTY_PHONE_SCREEN || "dashboard";

function HomeFrame({ children }: { children: ReactNode }) {
  return (
    <View style={{ flex: 1, height: "100%", backgroundColor: "#07111B" }}>
      <View style={{ flex: 1, minHeight: 0, height: "100%", overflow: "hidden" }}>{children}</View>
      <PhoneTabBar />
    </View>
  );
}

function App() {
  const mode = screen();
  const [ready] = useState(true);
  if (!ready) return null;
  if (mode === "nav" || mode === "more") {
    return (
      <HomeFrame>
        <Tonight />
      </HomeFrame>
    );
  }
  if (mode === "parties") {
    return <HomeFrame><PartyList /></HomeFrame>;
  }
  if (mode === "join") {
    return <HomeFrame><JoinParty /></HomeFrame>;
  }
  if (mode === "library") {
    return <HomeFrame><LibraryScreen /></HomeFrame>;
  }
  if (mode === "equipment") {
    return <HomeFrame><PhoneEquipment /></HomeFrame>;
  }
  return (
    <View style={{ flex: 1, height: "100%", backgroundColor: "#07111B" }}>
      <PartyRoom />
    </View>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<App />);
