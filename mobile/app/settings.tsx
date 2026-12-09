import { Redirect } from "expo-router";
import { isDesktopHostShell } from "../src/hosting";
import { StarboardSettings } from "../src/Starboard";

export default function Settings() {
  return isDesktopHostShell() ? <StarboardSettings /> : <Redirect href="/profile" />;
}
