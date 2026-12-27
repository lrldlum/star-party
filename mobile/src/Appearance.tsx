// Light / Dark / System appearance for desktop, web, iOS, and Android.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { Appearance as RnAppearance, Platform, Pressable, Text, View } from "react-native";
import {
  APPEARANCE_KEY, applyAppearanceDom, readAppearancePref, resolveAppearance,
  writeAppearancePref, type AppearancePref, type ColorScheme, type ResolvedAppearance,
} from "./appearancePref";
import { applyPhoneAppearance } from "./phoneTokens";
import { useNightMode } from "./NightMode";
import { applyResolvedPalette, colors, currentAppearance, font, themeRevision } from "./theme";
import { webStore } from "./nightTheme";
import { themedSheet } from "./themedStyles";

type AppearanceState = {
  pref: AppearancePref;
  resolved: ResolvedAppearance;
  systemScheme: ColorScheme;
  revision: number;
  setPref(pref: AppearancePref): void;
  cycleResolved(): void;
};

const AppearanceContext = createContext<AppearanceState>({
  pref: "system",
  resolved: "dark",
  systemScheme: "dark",
  revision: 0,
  setPref: () => {},
  cycleResolved: () => {},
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

function readSystemScheme(): ColorScheme {
  try {
    const scheme = RnAppearance.getColorScheme();
    if (scheme === "light" || scheme === "dark") return scheme;
  } catch { /* native module optional in tests */ }
  try {
    const media = (globalThis as { matchMedia?: (q: string) => { matches: boolean } }).matchMedia;
    if (media?.("(prefers-color-scheme: light)").matches) return "light";
  } catch { /* no DOM */ }
  return "dark";
}

function ensureLightCss() {
  if (Platform.OS !== "web") return;
  try {
    const doc = (globalThis as { document?: Document }).document;
    if (!doc || doc.getElementById("sp-light-overrides")) return;
    const link = doc.createElement("link");
    link.id = "sp-light-overrides";
    link.rel = "stylesheet";
    link.href = "/static/starboard/light_overrides.css";
    doc.head.appendChild(link);
  } catch { /* no DOM */ }
}

function applyResolved(pref: AppearancePref, resolved: ResolvedAppearance) {
  if (currentAppearance() !== resolved) applyResolvedPalette(resolved);
  applyPhoneAppearance(resolved);
  if (Platform.OS !== "web") return;
  try {
    const doc = (globalThis as { document?: Document }).document;
    if (!doc) return;
    applyAppearanceDom(doc.documentElement, pref, resolved);
    doc.body.style.backgroundColor = resolved === "night" ? "#000000" : resolved === "light" ? "#FFFFFF" : colors.bg;
    ensureLightCss();
  } catch { /* no DOM */ }
}

export function AppearanceProvider({ children }: { children: ReactNode }) {
  const { night } = useNightMode();
  const [pref, setPrefState] = useState<AppearancePref>(() => readAppearancePref(webStore()));
  const [systemScheme, setSystemScheme] = useState<ColorScheme>(() => readSystemScheme());
  const resolved = resolveAppearance(pref, systemScheme, night);
  const [revision, setRevision] = useState(0);
  // Paint tokens during render so the first Light Mode frame is not stuck on Dark colors.
  if (currentAppearance() !== resolved) {
    applyResolvedPalette(resolved);
    applyPhoneAppearance(resolved);
  }

  const persist = useCallback((next: AppearancePref) => {
    writeAppearancePref(webStore(), next);
    if (Platform.OS !== "web") void writeNative(APPEARANCE_KEY, next);
  }, []);

  const setPref = useCallback((next: AppearancePref) => {
    const clean = next === "light" || next === "dark" || next === "system" ? next : "system";
    setPrefState(clean);
    persist(clean);
  }, [persist]);

  useEffect(() => {
    if (Platform.OS === "web") return;
    void (async () => {
      const saved = await readNative(APPEARANCE_KEY);
      if (saved) setPrefState(readAppearancePref({ getItem: () => saved, setItem: () => {} }));
    })();
  }, []);

  useEffect(() => {
    const sub = RnAppearance.addChangeListener?.(({ colorScheme }) => {
      if (colorScheme === "light" || colorScheme === "dark") setSystemScheme(colorScheme);
    });
    let media: { addEventListener?: Function; removeEventListener?: Function; addListener?: Function; removeListener?: Function } | null = null;
    try {
      media = (globalThis as { matchMedia?: (q: string) => typeof media }).matchMedia?.("(prefers-color-scheme: light)") ?? null;
      const onChange = () => setSystemScheme(readSystemScheme());
      media?.addEventListener?.("change", onChange);
      media?.addListener?.(onChange);
      return () => {
        sub?.remove?.();
        media?.removeEventListener?.("change", onChange);
        media?.removeListener?.(onChange);
      };
    } catch {
      return () => { sub?.remove?.(); };
    }
  }, []);

  useEffect(() => {
    applyResolved(pref, resolved);
    setRevision(themeRevision);
  }, [pref, resolved]);

  const value = useMemo<AppearanceState>(() => ({
    pref,
    resolved,
    systemScheme,
    revision,
    setPref,
    cycleResolved: () => setPref(resolved === "light" ? "dark" : "light"),
  }), [pref, resolved, systemScheme, setPref, revision]);

  return <AppearanceContext.Provider value={value}>{children}</AppearanceContext.Provider>;
}

export function useAppearance(): AppearanceState {
  return useContext(AppearanceContext);
}

export function AppearanceSegmented() {
  const { pref, setPref, resolved } = useAppearance();
  const options: AppearancePref[] = ["system", "light", "dark"];
  const labels = { system: "System", light: "Light", dark: "Dark" };
  if (Platform.OS === "web") {
    return (
      <div className="sb-appearance-seg" data-testid="appearance-segmented" role="group" aria-label="Appearance">
        {options.map((option) => (
          <button
            key={option}
            type="button"
            data-testid={`appearance-${option}`}
            aria-pressed={pref === option}
            onClick={() => setPref(option)}
          >
            {labels[option]}
          </button>
        ))}
      </div>
    );
  }
  return (
    <View style={styles.seg} testID="appearance-segmented" accessibilityRole="tablist">
      {options.map((option) => {
        const on = pref === option;
        return (
          <Pressable
            key={option}
            testID={`appearance-${option}`}
            onPress={() => setPref(option)}
            accessibilityRole="button"
            accessibilityState={{ selected: on }}
            style={[styles.segBtn, on && styles.segBtnOn, resolved === "light" && styles.segBtnLight]}
          >
            <Text style={[styles.segText, on && styles.segTextOn]}>{labels[option]}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

export function AppearanceToggle({ compact = false }: { compact?: boolean }) {
  const { resolved, cycleResolved, pref } = useAppearance();
  const label = resolved === "light" ? "Light" : "Dark";
  return (
    <Pressable
      onPress={cycleResolved}
      testID="appearance-toggle"
      accessibilityRole="button"
      accessibilityLabel={`Appearance ${pref}. Switch to ${resolved === "light" ? "Dark" : "Light"}`}
      style={[styles.toggle, compact && styles.toggleCompact, resolved === "light" && styles.toggleLight]}
    >
      <Text style={[styles.toggleText, resolved === "light" && styles.toggleTextLight]}>{compact ? (resolved === "light" ? "☀" : "☾") : label}</Text>
    </Pressable>
  );
}

export function AppearanceHeaderToggle() {
  const { resolved, cycleResolved } = useAppearance();
  return (
    <button
      className="sb-button sb-theme-toggle"
      type="button"
      data-testid="appearance-toggle"
      aria-label={`Switch to ${resolved === "light" ? "Dark" : "Light"} appearance`}
      onClick={cycleResolved}
    >
      {resolved === "light" ? "Light" : "Dark"}
    </button>
  );
}

const styles = themedSheet(() => ({
  seg: {
    flexDirection: "row",
    borderRadius: 10,
    borderWidth: 1,
    borderColor: colors.line,
    overflow: "hidden",
    alignSelf: "flex-start",
  },
  segBtn: { minHeight: 44, minWidth: 72, paddingHorizontal: 12, alignItems: "center", justifyContent: "center" },
  segBtnOn: { backgroundColor: colors.surf3 },
  segBtnLight: { backgroundColor: "rgba(0,0,0,0.06)" },
  segText: { color: colors.ink2, fontFamily: font.sb, fontSize: 13 },
  segTextOn: { color: colors.pri, fontFamily: font.b },
  toggle: {
    minHeight: 30,
    minWidth: 30,
    paddingHorizontal: 10,
    borderRadius: 15,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.surf,
    alignItems: "center",
    justifyContent: "center",
  },
  toggleCompact: { width: 30, height: 30, paddingHorizontal: 0 },
  toggleLight: { backgroundColor: "#FFFFFF", borderColor: "rgba(0,0,0,.08)" },
  toggleText: { color: colors.ink, fontFamily: font.sb, fontSize: 12 },
  toggleTextLight: { color: "#1D1D1F" },
}));
