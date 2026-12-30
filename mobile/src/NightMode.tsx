// Persistent one-tap Red-Light Night Mode for iPhone, Android, and the Windows/web shell.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";
import {
  applyNightClass, canvasIsRedTinted, NIGHT_CSS, readCanvasColorPref, readNightPref, rnThemeProps,
  webStore, writeCanvasColorPref, writeNightPref,
} from "./nightTheme";
import { applyNightPalette, applyResolvedPalette, colors, font } from "./theme";
import { applyPhoneAppearance } from "./phoneTokens";
import { applyAppearanceDom, readAppearancePref, resolveAppearance, type ColorScheme } from "./appearancePref";
import { themedSheet } from "./themedStyles";

type NightState = {
  night: boolean;
  inspectColor: boolean;
  canvasTinted: boolean;
  setNight(on: boolean): void;
  toggleNight(): void;
  setInspectColor(on: boolean): void;
  toggleInspectColor(): void;
};

const NightContext = createContext<NightState>({
  night: false,
  inspectColor: false,
  canvasTinted: false,
  setNight: () => {},
  toggleNight: () => {},
  setInspectColor: () => {},
  toggleInspectColor: () => {},
});

async function readNative(key: string): Promise<string | null> {
  try {
    const SecureStore = require("expo-secure-store") as { getItemAsync(k: string): Promise<string | null> };
    return await SecureStore.getItemAsync(key);
  } catch {
    return null;
  }
}

async function writeNative(key: string, value: string): Promise<void> {
  try {
    const SecureStore = require("expo-secure-store") as { setItemAsync(k: string, v: string): Promise<void> };
    await SecureStore.setItemAsync(key, value);
  } catch { /* preference is optional */ }
}

function applyDom(night: boolean, inspectColor: boolean) {
  if (Platform.OS !== "web") return;
  try {
    const doc = (globalThis as { document?: Document }).document;
    if (!doc) return;
    applyNightClass(doc.documentElement, night, inspectColor);
    if (!doc.getElementById("sp-night-style")) {
      const style = doc.createElement("style");
      style.id = "sp-night-style";
      style.textContent = NIGHT_CSS;
      doc.head.appendChild(style);
    }
    const pref = readAppearancePref(webStore());
    let system: ColorScheme = "dark";
    try {
      const media = (globalThis as { matchMedia?: (q: string) => { matches: boolean } }).matchMedia;
      system = media?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
    } catch { /* no media */ }
    const resolved = resolveAppearance(pref, system, night);
    applyAppearanceDom(doc.documentElement, pref, resolved);
    applyResolvedPalette(resolved);
    applyPhoneAppearance(resolved);
    doc.body.style.backgroundColor = night ? "#000000" : resolved === "light" ? "#FFFFFF" : colors.bg;
  } catch { /* no DOM */ }
}

export function NightModeProvider({ children }: { children: ReactNode }) {
  const [night, setNightState] = useState(() => readNightPref(webStore()));
  const [inspectColor, setInspectState] = useState(() => readCanvasColorPref(webStore()));

  const persistNight = useCallback((on: boolean) => {
    writeNightPref(webStore(), on);
    if (Platform.OS !== "web") void writeNative("sp-night", on ? "1" : "0");
  }, []);
  const persistCanvas = useCallback((on: boolean) => {
    writeCanvasColorPref(webStore(), on);
    if (Platform.OS !== "web") void writeNative("sp-night-canvas", on ? "color" : "red");
  }, []);

  const setNight = useCallback((on: boolean) => {
    setNightState(on);
    persistNight(on);
  }, [persistNight]);
  const setInspectColor = useCallback((on: boolean) => {
    setInspectState(on);
    persistCanvas(on);
  }, [persistCanvas]);

  useEffect(() => {
    if (Platform.OS === "web") return;
    void (async () => {
      const saved = await readNative("sp-night");
      const canvas = await readNative("sp-night-canvas");
      if (saved === "1" || saved === "0") setNightState(saved === "1");
      if (canvas === "color" || canvas === "red") setInspectState(canvas === "color");
    })();
  }, []);

  useEffect(() => {
    applyNightPalette(night);
    applyDom(night, inspectColor);
  }, [night, inspectColor]);

  useEffect(() => {
    if (Platform.OS !== "web") return;
    const root = (globalThis as { document?: Document }).document?.documentElement;
    if (!root) return;
    const sync = () => {
      const on = root.classList.contains("night");
      const inspect = root.classList.contains("canvas-color");
      setNightState(on);
      setInspectState(inspect);
    };
    const observer = new MutationObserver(sync);
    observer.observe(root, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, []);

  const value = useMemo<NightState>(() => ({
    night,
    inspectColor,
    canvasTinted: canvasIsRedTinted(night, inspectColor),
    setNight,
    toggleNight: () => setNight(!night),
    setInspectColor,
    toggleInspectColor: () => setInspectColor(!inspectColor),
  }), [night, inspectColor, setNight, setInspectColor]);

  const theme = rnThemeProps(night);
  return (
    <NightContext.Provider value={value}>
      <View style={{ flex: 1, backgroundColor: night ? "#000000" : colors.bg }} testID={theme.testID} nativeID={theme.nativeID} accessibilityLabel={theme.accessibilityLabel}>
        {children}
        {night && !inspectColor && Platform.OS !== "web" ? (
          <View pointerEvents="none" style={styles.overlay} testID="night-red-overlay" />
        ) : null}
      </View>
    </NightContext.Provider>
  );
}

export function useNightMode(): NightState {
  return useContext(NightContext);
}

export function NightModeToggle({ compact = false }: { compact?: boolean }) {
  const { night, toggleNight } = useNightMode();
  const label = night ? "Red-light on" : "Red-light";
  return (
    <Pressable
      onPress={toggleNight}
      testID="night-mode-toggle"
      accessibilityRole="switch"
      accessibilityState={{ checked: night }}
      accessibilityLabel="Red-Light Night Mode"
      style={[styles.toggle, compact && styles.toggleCompact, night && styles.toggleOn]}
    >
      <View style={[styles.dot, night && styles.dotOn]} />
      {compact ? null : <Text style={[styles.toggleText, night && styles.toggleTextOn]}>{label}</Text>}
    </Pressable>
  );
}

export function CanvasTintToggle() {
  const { night, inspectColor, toggleInspectColor } = useNightMode();
  if (!night) return null;
  return (
    <Pressable
      onPress={toggleInspectColor}
      testID="canvas-color-toggle"
      accessibilityRole="switch"
      accessibilityState={{ checked: inspectColor }}
      accessibilityLabel={inspectColor ? "Show red-tinted canvas" : "Inspect canvas colour"}
      style={[styles.canvasBtn, inspectColor && styles.canvasBtnOn]}
    >
      <Text style={styles.canvasText}>{inspectColor ? "Red canvas" : "Inspect color"}</Text>
    </Pressable>
  );
}

const styles = themedSheet(() => ({
  overlay: {
    ...StyleSheet.absoluteFill,
    backgroundColor: "#FF0000",
    mixBlendMode: "multiply",
    zIndex: 2147483000,
  },
  toggle: {
    minHeight: 30,
    paddingHorizontal: 10,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.surf,
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  toggleCompact: { width: 30, height: 30, paddingHorizontal: 0, justifyContent: "center" },
  toggleOn: { borderColor: "#FF0000", backgroundColor: "#1A0000" },
  toggleText: { color: colors.ink, fontFamily: font.sb, fontSize: 12 },
  toggleTextOn: { color: "#FF0000" },
  dot: { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.ink3 },
  dotOn: { backgroundColor: "#FF0000" },
  canvasBtn: {
    minHeight: 32,
    paddingHorizontal: 10,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: "#7A0000",
    backgroundColor: "#140000",
    justifyContent: "center",
  },
  canvasBtnOn: { borderColor: "#FF0000" },
  canvasText: { color: "#FF0000", fontFamily: font.sb, fontSize: 12 },
}));
