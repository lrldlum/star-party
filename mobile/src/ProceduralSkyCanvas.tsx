// Full-width Home sky: gradient, Bortle glow, stars, optional Milky Way, moon, clouds, treeline.
import { useEffect, useMemo, useRef, useState } from "react";
import { Animated, Easing, Platform, View } from "react-native";
import type { MoonPhaseName } from "./skyForecastMath";

type SkyProps = {
  bortle?: number | null;
  cloud?: number | null;
  moonPhase?: MoonPhaseName | null;
  moonPct?: number | null;
  moonCycle?: number | null;
  light?: boolean;
};

type Star = { x: number; y: number; mag: number; tint: string; phase: number; speed: number };

function hash(n: number): number {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

function starCount(bortle: number): number {
  if (bortle <= 2) return 140;
  if (bortle <= 3) return 110;
  if (bortle <= 5) return 64;
  if (bortle <= 7) return 28;
  return 12;
}

function skyPalette(bortle: number, moonPct: number): { top: string; mid: string; horizon: string; glow: string } {
  const moonLift = Math.min(18, moonPct * 0.16);
  if (bortle <= 2) {
    return { top: "#04070E", mid: "#0A1422", horizon: `rgb(${16 + moonLift}, ${24 + moonLift}, ${38 + moonLift})`, glow: "rgba(70, 92, 130, 0.18)" };
  }
  if (bortle <= 4) {
    return { top: "#07101C", mid: "#122033", horizon: `rgb(${34 + moonLift}, ${48 + moonLift}, ${68 + moonLift})`, glow: "rgba(120, 150, 190, 0.28)" };
  }
  if (bortle <= 6) {
    return { top: "#121A28", mid: "#243246", horizon: `rgb(${78 + moonLift}, ${86 + moonLift}, ${96 + moonLift})`, glow: "rgba(196, 176, 132, 0.34)" };
  }
  return { top: "#2A241E", mid: "#4A3C30", horizon: `rgb(${138 + moonLift * 0.3}, ${104 + moonLift * 0.2}, ${72})`, glow: "rgba(232, 168, 92, 0.46)" };
}

function starTint(seed: number): string {
  const roll = hash(seed);
  if (roll > 0.86) return "#FFE7B8";
  if (roll > 0.68) return "#D7E6FF";
  if (roll > 0.52) return "#F4D7C8";
  return "#F7F8FC";
}

function makeStars(bortle: number): Star[] {
  return Array.from({ length: starCount(bortle) }, (_, i) => ({
    x: hash(i + 3),
    y: hash(i + 19) * 0.72,
    mag: 0.35 + hash(i + 41) * 0.95,
    tint: starTint(i + 7),
    phase: hash(i + 73) * Math.PI * 2,
    speed: 0.7 + hash(i + 91) * 1.4,
  }));
}

function moonPoint(cycle: number): { x: number; y: number } {
  const t = ((cycle % 1) + 1) % 1;
  return { x: 0.18 + t * 0.64, y: 0.34 - Math.sin(t * Math.PI) * 0.16 };
}

function paintSky(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  opts: { bortle: number; cloud: number; moonPct: number; moonPhase: MoonPhaseName; moonCycle: number; stars: Star[]; time: number },
) {
  const { bortle, cloud, moonPct, moonPhase, moonCycle, stars, time } = opts;
  const palette = skyPalette(bortle, moonPct);
  const sky = ctx.createLinearGradient(0, 0, 0, height);
  sky.addColorStop(0, palette.top);
  sky.addColorStop(0.55, palette.mid);
  sky.addColorStop(1, palette.horizon);
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, width, height);

  const glow = ctx.createRadialGradient(width * 0.5, height * 1.02, height * 0.08, width * 0.5, height * 0.92, width * 0.62);
  glow.addColorStop(0, palette.glow);
  glow.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, width, height);

  if (bortle <= 3) {
    ctx.save();
    ctx.translate(width * 0.52, height * 0.38);
    ctx.rotate(-0.42);
    const band = ctx.createLinearGradient(0, -height * 0.16, 0, height * 0.16);
    band.addColorStop(0, "rgba(210,220,235,0)");
    band.addColorStop(0.5, `rgba(214,222,236,${bortle === 1 ? 0.22 : bortle === 2 ? 0.16 : 0.10})`);
    band.addColorStop(1, "rgba(210,220,235,0)");
    ctx.fillStyle = band;
    ctx.fillRect(-width * 0.7, -height * 0.18, width * 1.4, height * 0.36);
    for (let i = 0; i < 48; i += 1) {
      const px = (hash(i + 200) - 0.5) * width * 1.2;
      const py = (hash(i + 240) - 0.5) * height * 0.22;
      ctx.fillStyle = `rgba(230,236,246,${0.025 + hash(i + 280) * 0.04})`;
      ctx.beginPath();
      ctx.ellipse(px, py, 6 + hash(i + 300) * 10, 2 + hash(i + 320) * 4, 0, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }

  const cloudFade = cloud > 80 ? 0.22 : cloud > 45 ? 0.5 : 1;
  for (const star of stars) {
    const twinkle = 0.55 + 0.45 * Math.sin(time * star.speed + star.phase);
    const size = 0.45 + star.mag * 0.7;
    ctx.globalAlpha = Math.min(1, (0.35 + star.mag * 0.4) * twinkle * cloudFade);
    ctx.fillStyle = star.tint;
    ctx.beginPath();
    ctx.arc(star.x * width, star.y * height, size, 0, Math.PI * 2);
    ctx.fill();
    if (star.mag > 1.05) {
      ctx.globalAlpha *= 0.22;
      ctx.beginPath();
      ctx.arc(star.x * width, star.y * height, size * 1.8, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  ctx.globalAlpha = 1;

  const moon = moonPoint(moonCycle);
  const mx = moon.x * width;
  const my = moon.y * height;
  const radius = Math.max(11, Math.min(18, height * 0.07));
  const glowR = radius * (moonPct > 80 ? 3.4 : 2.6);
  const moonGlow = ctx.createRadialGradient(mx, my, radius * 0.4, mx, my, glowR);
  moonGlow.addColorStop(0, `rgba(255,244,214,${0.18 + moonPct / 280})`);
  moonGlow.addColorStop(1, "rgba(255,244,214,0)");
  ctx.fillStyle = moonGlow;
  ctx.beginPath();
  ctx.arc(mx, my, glowR, 0, Math.PI * 2);
  ctx.fill();

  ctx.save();
  ctx.beginPath();
  ctx.arc(mx, my, radius, 0, Math.PI * 2);
  ctx.clip();
  ctx.fillStyle = moonPct <= 4 ? "#2A3140" : "#F3E6C4";
  ctx.fillRect(mx - radius, my - radius, radius * 2, radius * 2);
  if (moonPct > 4 && moonPct < 96) {
    const waxing = moonPhase.startsWith("waxing") || moonPhase === "first-quarter" || moonPhase === "new";
    const shift = (moonPct / 100) * radius * 2;
    ctx.fillStyle = "#1A2230";
    ctx.beginPath();
    ctx.ellipse(mx + (waxing ? -shift : shift), my, radius * 1.02, radius * 1.02, 0, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();

  const cloudCount = cloud <= 8 ? 0 : cloud <= 35 ? 3 : cloud <= 65 ? 5 : 8;
  for (let i = 0; i < cloudCount; i += 1) {
    const cx = (0.08 + hash(i + 11) * 0.84) * width;
    const cy = (0.16 + hash(i + 29) * 0.38) * height;
    const cw = 70 + hash(i + 47) * 90;
    const ch = 18 + hash(i + 61) * 16;
    const alpha = 0.16 + (cloud / 100) * 0.28;
    for (let puff = 0; puff < 4; puff += 1) {
      const px = cx + (puff - 1.5) * cw * 0.22;
      const py = cy + (hash(i * 9 + puff) - 0.5) * 8;
      const puffGrad = ctx.createRadialGradient(px, py, 2, px, py, cw * 0.28);
      puffGrad.addColorStop(0, bortle >= 7 ? `rgba(214,186,150,${alpha})` : `rgba(226,232,240,${alpha})`);
      puffGrad.addColorStop(1, "rgba(226,232,240,0)");
      ctx.fillStyle = puffGrad;
      ctx.beginPath();
      ctx.ellipse(px, py, cw * 0.3, ch * 0.7, 0, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  const ground = height * 0.78;
  ctx.fillStyle = "#07090C";
  ctx.beginPath();
  ctx.moveTo(0, height);
  ctx.lineTo(0, ground + 10);
  const trees = 18;
  for (let i = 0; i <= trees; i += 1) {
    const x = (i / trees) * width;
    const kind = hash(i + 400);
    if (kind > 0.62) {
      const h = 22 + hash(i + 420) * 28;
      ctx.lineTo(x - 7, ground + 8);
      ctx.lineTo(x, ground + 8 - h);
      ctx.lineTo(x + 7, ground + 8);
    } else if (kind > 0.28) {
      const h = 16 + hash(i + 440) * 18;
      ctx.lineTo(x - 10, ground + 10);
      ctx.quadraticCurveTo(x, ground + 10 - h, x + 10, ground + 10);
    } else {
      ctx.lineTo(x, ground + 12);
    }
  }
  ctx.lineTo(width, height);
  ctx.closePath();
  ctx.fill();

  const hx = width * 0.72;
  const hy = ground + 6;
  ctx.fillStyle = "#07090C";
  ctx.fillRect(hx, hy - 16, 46, 22);
  ctx.beginPath();
  ctx.moveTo(hx - 6, hy - 16);
  ctx.lineTo(hx + 23, hy - 34);
  ctx.lineTo(hx + 52, hy - 16);
  ctx.closePath();
  ctx.fill();
  ctx.fillRect(hx + 30, hy - 40, 6, 12);
}

function NativeSky({ bortle, cloud, moonPhase, moonPct, moonCycle }: { bortle: number; cloud: number; moonPhase: MoonPhaseName; moonPct: number; moonCycle: number }) {
  const palette = skyPalette(bortle, moonPct);
  const stars = useMemo(() => makeStars(bortle), [bortle]);
  const twinkle = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    const loop = Animated.loop(Animated.timing(twinkle, { toValue: 1, duration: 2400, easing: Easing.inOut(Easing.sin), useNativeDriver: true }));
    loop.start();
    return () => loop.stop();
  }, [twinkle]);
  const moon = moonPoint(moonCycle);
  const clouds = cloud <= 8 ? 0 : cloud <= 35 ? 3 : cloud <= 65 ? 5 : 8;
  return (
    <View style={{ flex: 1, overflow: "hidden", backgroundColor: palette.top }}>
      <View style={{ position: "absolute", left: 0, right: 0, top: 0, bottom: 0, backgroundColor: palette.mid, opacity: 0.55 }} />
      <View style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: "42%", backgroundColor: palette.horizon }} />
      <View style={{ position: "absolute", left: "8%", right: "8%", bottom: "-8%", height: "46%", borderRadius: 220, backgroundColor: palette.glow }} />
      {bortle <= 3 ? <View style={{ position: "absolute", left: "18%", top: "18%", width: "64%", height: 36, borderRadius: 20, backgroundColor: "rgba(214,222,236,0.12)", transform: [{ rotate: "-18deg" }] }} /> : null}
      {stars.map((star, index) => (
        <Animated.View
          key={index}
          style={{
            position: "absolute",
            left: `${star.x * 100}%`,
            top: `${star.y * 100}%`,
            width: star.mag,
            height: star.mag,
            borderRadius: star.mag,
            backgroundColor: star.tint,
            opacity: twinkle.interpolate({ inputRange: [0, 0.5, 1], outputRange: [0.35 + star.mag * 0.15, 0.95, 0.4 + star.mag * 0.1] }),
          }}
        />
      ))}
      {Array.from({ length: clouds }, (_, i) => (
        <View key={`cloud-${i}`} style={{ position: "absolute", left: `${8 + hash(i + 11) * 70}%`, top: `${16 + hash(i + 29) * 30}%`, width: 78 + hash(i + 47) * 40, height: 28, borderRadius: 20, backgroundColor: "rgba(226,232,240,0.18)" }} />
      ))}
      <View style={{ position: "absolute", left: `${moon.x * 100}%`, top: `${moon.y * 100}%`, width: 28, height: 28, marginLeft: -14, marginTop: -14, borderRadius: 14, backgroundColor: "rgba(255,244,214,0.22)" }} />
      <View style={{ position: "absolute", left: `${moon.x * 100}%`, top: `${moon.y * 100}%`, width: 18, height: 18, marginLeft: -9, marginTop: -9, borderRadius: 9, backgroundColor: moonPct <= 4 ? "#2A3140" : "#F3E6C4", overflow: "hidden" }}>
        {moonPct > 4 && moonPct < 96 ? (
          <View style={{ position: "absolute", top: 0, bottom: 0, width: `${Math.round((1 - moonPct / 100) * 100)}%`, backgroundColor: "#1A2230", ...(moonPhase.startsWith("waxing") || moonPhase === "first-quarter" ? { left: 0 } : { right: 0 }) }} />
        ) : null}
      </View>
      <View style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: 46, backgroundColor: "#07090C" }} />
      {Array.from({ length: 11 }, (_, i) => (
        <View key={`pine-${i}`} style={{ position: "absolute", left: `${4 + i * 8.4}%`, bottom: 28, width: 0, height: 0, borderLeftWidth: 8, borderRightWidth: 8, borderBottomWidth: 22 + (i % 3) * 6, borderLeftColor: "transparent", borderRightColor: "transparent", borderBottomColor: "#07090C" }} />
      ))}
      <View style={{ position: "absolute", right: "16%", bottom: 28, width: 42, height: 20, backgroundColor: "#07090C" }} />
      <View style={{ position: "absolute", right: "15%", bottom: 46, width: 0, height: 0, borderLeftWidth: 24, borderRightWidth: 24, borderBottomWidth: 16, borderLeftColor: "transparent", borderRightColor: "transparent", borderBottomColor: "#07090C" }} />
    </View>
  );
}

export function ProceduralSkyCanvas({ bortle, cloud, moonPhase, moonPct, moonCycle, light = false }: SkyProps) {
  const bortleN = Math.max(1, Math.min(9, Math.round(bortle || 5)));
  const cloudN = Math.max(0, Math.min(100, cloud ?? 0));
  const moonN = Math.max(0, Math.min(100, moonPct ?? 0));
  const cycle = moonCycle ?? 0.25;
  const phase = moonPhase || "waxing-crescent";
  const stars = useMemo(() => makeStars(bortleN), [bortleN]);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });

  useEffect(() => {
    if (Platform.OS !== "web") return;
    const canvas = canvasRef.current;
    if (!canvas || size.width < 2 || size.height < 2) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const dpr = Math.min(2, (globalThis as { devicePixelRatio?: number }).devicePixelRatio || 1);
    canvas.width = Math.round(size.width * dpr);
    canvas.height = Math.round(size.height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    let raf = 0;
    const draw = (now: number) => {
      paintSky(ctx, size.width, size.height, { bortle: bortleN, cloud: cloudN, moonPct: moonN, moonPhase: phase, moonCycle: cycle, stars, time: now / 1000 });
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [bortleN, cloudN, cycle, moonN, phase, size.height, size.width, stars]);

  if (Platform.OS !== "web") {
    return (
      <View style={{ flex: 1 }} testID="procedural-sky">
        <NativeSky bortle={bortleN} cloud={cloudN} moonPhase={phase} moonPct={moonN} moonCycle={cycle} />
      </View>
    );
  }

  const { unstable_createElement } = require("react-native-web") as { unstable_createElement: (...args: unknown[]) => ReturnType<typeof View> };
  return (
    <View
      style={{ flex: 1, overflow: "hidden", backgroundColor: light ? "#07101C" : "#04070E" }}
      testID="procedural-sky"
      onLayout={(event) => setSize({ width: event.nativeEvent.layout.width, height: event.nativeEvent.layout.height })}
    >
      {unstable_createElement("canvas", {
        ref: (node: HTMLCanvasElement | null) => { canvasRef.current = node; },
        width: Math.max(1, Math.round(size.width)),
        height: Math.max(1, Math.round(size.height)),
        style: { width: size.width || "100%", height: size.height || "100%", display: "block" },
        "aria-hidden": true,
      })}
    </View>
  );
}
