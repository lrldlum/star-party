// Realistic procedural night sky for the Home hero: stars, Bortle glow, clouds, moon, treeline.
import { useMemo } from "react";
import { View } from "react-native";
import type { MoonPhaseName } from "./skyForecastMath";

type SkyProps = {
  bortle?: number | null;
  cloud?: number | null;
  moonPhase?: MoonPhaseName | null;
  moonPct?: number | null;
  light?: boolean;
};

function hash(n: number): number {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

function starCount(bortle: number): number {
  if (bortle <= 2) return 90;
  if (bortle <= 4) return 58;
  if (bortle <= 6) return 32;
  if (bortle <= 8) return 16;
  return 9;
}

function skyStops(bortle: number, moonPct: number, light: boolean): { top: string; mid: string; horizon: string } {
  const moonLift = Math.min(28, moonPct * 0.22);
  if (bortle <= 2) {
    return {
      top: light ? "#0B1220" : "#05070C",
      mid: light ? "#121A2A" : "#0A1018",
      horizon: `rgb(${18 + moonLift}, ${24 + moonLift}, ${36 + moonLift})`,
    };
  }
  if (bortle <= 4) {
    return {
      top: "#101826",
      mid: "#1A2436",
      horizon: `rgb(${36 + moonLift}, ${46 + moonLift}, ${62 + moonLift})`,
    };
  }
  if (bortle <= 6) {
    return {
      top: "#1C2838",
      mid: "#2A3A4E",
      horizon: `rgb(${70 + moonLift}, ${78 + moonLift}, ${88 + moonLift})`,
    };
  }
  return {
    top: "#3A332C",
    mid: "#5A4A3A",
    horizon: `rgb(${120 + moonLift * 0.4}, ${92 + moonLift * 0.3}, ${64})`,
  };
}

function MoonGlyph({ phase, pct }: { phase: MoonPhaseName; pct: number }) {
  const lit = Math.max(0.08, Math.min(1, pct / 100));
  const waxing = phase.startsWith("waxing") || phase === "first-quarter" || phase === "new";
  const full = phase === "full" || pct >= 96;
  const dark = phase === "new" || pct <= 4;
  return (
    <View style={{ width: 22, height: 22, borderRadius: 11, backgroundColor: dark ? "#2A3140" : "#E8E4D4", overflow: "hidden", borderWidth: 1, borderColor: "rgba(255,255,255,0.35)" }}>
      {!full && !dark ? (
        <View
          style={{
            position: "absolute",
            top: 0,
            bottom: 0,
            width: `${Math.round((1 - lit) * 100)}%`,
            backgroundColor: "#1A2230",
            ...(waxing ? { left: 0 } : { right: 0 }),
          }}
        />
      ) : null}
    </View>
  );
}

export function ProceduralSkyCanvas({ bortle, cloud, moonPhase, moonPct, light = false }: SkyProps) {
  const bortleN = Math.max(1, Math.min(9, Math.round(bortle || 5)));
  const cloudN = Math.max(0, Math.min(100, cloud ?? 0));
  const moonN = Math.max(0, Math.min(100, moonPct ?? 0));
  const phase = moonPhase || "waxing-crescent";
  const stops = skyStops(bortleN, moonN, light);
  const stars = useMemo(() => {
    const count = starCount(bortleN);
    return Array.from({ length: count }, (_, i) => ({
      left: `${Math.round(hash(i + 1) * 96)}%`,
      top: `${Math.round(hash(i + 17) * 62)}%`,
      size: hash(i + 41) > 0.82 ? 2.2 : 1.3,
      opacity: 0.35 + hash(i + 73) * 0.65,
    }));
  }, [bortleN]);
  const clouds = cloudN <= 10 ? 0 : cloudN <= 40 ? 2 : cloudN <= 70 ? 3 : 5;
  const milky = bortleN <= 2;

  return (
    <View style={{ flex: 1, overflow: "hidden", backgroundColor: stops.top }} testID="procedural-sky">
      <View style={{ position: "absolute", left: 0, right: 0, top: 0, height: "55%", backgroundColor: stops.top }} />
      <View style={{ position: "absolute", left: 0, right: 0, top: "40%", height: "35%", backgroundColor: stops.mid, opacity: 0.92 }} />
      <View style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: "38%", backgroundColor: stops.horizon }} />
      {milky ? (
        <View style={{ position: "absolute", left: "18%", top: "8%", width: "28%", height: "54%", borderRadius: 40, backgroundColor: "rgba(210,220,235,0.10)", transform: [{ rotate: "-18deg" }] }} />
      ) : null}
      {stars.map((star, index) => (
        <View
          key={index}
          style={{
            position: "absolute",
            left: star.left,
            top: star.top,
            width: star.size,
            height: star.size,
            borderRadius: star.size,
            backgroundColor: "#F8FAFC",
            opacity: star.opacity * (cloudN > 70 ? 0.25 : cloudN > 40 ? 0.55 : 1),
          }}
        />
      ))}
      {Array.from({ length: clouds }, (_, i) => (
        <View
          key={`cloud-${i}`}
          style={{
            position: "absolute",
            left: `${8 + i * 16}%`,
            top: `${18 + (i % 3) * 10}%`,
            width: 46 + i * 8,
            height: 16 + (i % 2) * 6,
            borderRadius: 16,
            backgroundColor: bortleN >= 7 ? "rgba(210,180,140,0.38)" : "rgba(220,228,236,0.34)",
          }}
        />
      ))}
      <View style={{ position: "absolute", right: "14%", top: "16%" }}>
        <MoonGlyph phase={phase} pct={moonN} />
      </View>
      <View style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: 28, backgroundColor: "#07090C" }} />
      <View style={{ position: "absolute", left: "8%", bottom: 18, width: 0, height: 0, borderLeftWidth: 16, borderRightWidth: 16, borderBottomWidth: 22, borderLeftColor: "transparent", borderRightColor: "transparent", borderBottomColor: "#07090C" }} />
      <View style={{ position: "absolute", left: "22%", bottom: 16, width: 28, height: 18, backgroundColor: "#07090C" }} />
      <View style={{ position: "absolute", left: "26%", bottom: 30, width: 10, height: 8, backgroundColor: "#0B0E12" }} />
      <View style={{ position: "absolute", right: "10%", bottom: 14, width: 54, height: 26, backgroundColor: "#07090C" }} />
      <View style={{ position: "absolute", right: "18%", bottom: 36, width: 18, height: 14, backgroundColor: "#07090C" }} />
    </View>
  );
}
