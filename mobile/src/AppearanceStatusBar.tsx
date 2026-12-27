import { StatusBar } from "expo-status-bar";
import { Platform, StatusBar as RnStatusBar } from "react-native";
import { usePathname } from "expo-router";
import { useEffect } from "react";
import { isLiveCanvasPath, statusBarBackground, statusBarStyle } from "./appearancePref";
import { useAppearance } from "./Appearance";

export function AppearanceStatusBar({ liveCanvas = false }: { liveCanvas?: boolean }) {
  const { resolved } = useAppearance();
  const path = usePathname() || "";
  const live = liveCanvas || isLiveCanvasPath(path);
  const style = statusBarStyle(resolved, live);
  const backgroundColor = statusBarBackground(resolved, live);

  useEffect(() => {
    if (Platform.OS !== "android") return;
    try {
      RnStatusBar.setBarStyle(style === "light" ? "light-content" : "dark-content", true);
      const androidBar = RnStatusBar as typeof RnStatusBar & {
        setBackgroundColor?: (color: string, animated?: boolean) => void;
        setTranslucent?: (translucent: boolean) => void;
      };
      androidBar.setBackgroundColor?.(backgroundColor, true);
      androidBar.setTranslucent?.(true);
    } catch { /* native module optional in tests */ }
  }, [style, backgroundColor]);

  return <StatusBar hidden style={style} />;
}
