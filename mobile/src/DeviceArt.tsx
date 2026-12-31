// Original stylized device illustrations. No vendor photos or logos.
import { Platform, View } from "react-native";
import { phone } from "./phoneTokens";

type ArtKind = "asiair" | "nas" | "seestar" | "scope" | "laptop";

function WebSvg({ kind, light }: { kind: ArtKind; light: boolean }) {
  const { unstable_createElement } = require("react-native-web") as { unstable_createElement: (...args: unknown[]) => ReturnType<typeof View> };
  const ink = light ? "#1D1D1F" : "#F8FAFC";
  const accent = kind === "asiair" ? "#C2413A" : kind === "nas" ? "#0F766E" : kind === "seestar" ? "#334155" : phone.teal;
  const body = kind === "asiair"
    ? "M28 46h104v62H28z"
    : kind === "nas"
      ? "M34 38h92v78H34z"
      : kind === "seestar"
        ? "M70 28c18 0 28 16 28 34v46H42V62c0-18 10-34 28-34z"
        : kind === "laptop"
          ? "M30 48h100v52H30zM22 104h116v10H22z"
          : "M36 78h88v18H36zM78 30l28 48H50z";
  return unstable_createElement("svg", {
    width: 168, height: 140, viewBox: "0 0 160 140", "aria-hidden": true,
    children: [
      unstable_createElement("rect", { key: "bg", x: 8, y: 8, width: 144, height: 124, rx: 18, fill: light ? "#F5F7FA" : "#121A26" }),
      unstable_createElement("path", { key: "body", d: body, fill: accent }),
      unstable_createElement("circle", { key: "led", cx: 48, cy: 62, r: 4, fill: ink }),
      unstable_createElement("rect", { key: "port", x: 108, y: 88, width: 16, height: 8, rx: 2, fill: ink, opacity: 0.7 }),
    ],
  });
}

export function DeviceArt({ kind, light }: { kind: ArtKind; light: boolean }) {
  if (Platform.OS === "web") return <WebSvg kind={kind} light={light} />;
  const accent = kind === "asiair" ? "#C2413A" : kind === "nas" ? "#0F766E" : "#334155";
  return (
    <View style={{ width: 168, height: 140, borderRadius: 18, backgroundColor: light ? "#F5F7FA" : "#121A26", alignItems: "center", justifyContent: "center" }}>
      <View style={{ width: kind === "seestar" ? 54 : 96, height: kind === "seestar" ? 88 : 58, borderRadius: kind === "seestar" ? 27 : 10, backgroundColor: accent }} />
    </View>
  );
}
