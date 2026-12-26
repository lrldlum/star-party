import { StatusBar } from "expo-status-bar";
import { usePathname } from "expo-router";
import { isLiveCanvasPath, statusBarStyle } from "./appearancePref";
import { useAppearance } from "./Appearance";

export function AppearanceStatusBar() {
  const { resolved } = useAppearance();
  const path = usePathname() || "";
  const live = isLiveCanvasPath(path);
  return <StatusBar style={statusBarStyle(resolved, live)} />;
}
