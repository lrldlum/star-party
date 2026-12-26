// Unauthenticated / always shows the epic Home + Login page. A valid session restores into the app.
import { Redirect } from "expo-router";
import { useEffect, useState } from "react";
import { View } from "react-native";
import { isDesktopHostShell } from "../src/hosting";
import { StarboardHome } from "../src/Starboard";
import { EpicHomeLogin } from "../src/EpicHomeLogin";
import { hasValidSession, restoreTokenFromCookie } from "../src/session";
import { colors } from "../src/theme";

export default function Welcome() {
  const [ready, setReady] = useState(false);
  const [authed, setAuthed] = useState(false);
  useEffect(() => {
    let cancelled = false;
    void restoreTokenFromCookie().then(() => hasValidSession()).then((ok) => {
      if (cancelled) return;
      setAuthed(ok);
      setReady(true);
    });
    return () => { cancelled = true; };
  }, []);
  if (!ready) return <View style={{ flex: 1, backgroundColor: colors.bg }} />;
  if (!authed) return <EpicHomeLogin initialMode="signin" />;
  return isDesktopHostShell() ? <StarboardHome /> : <Redirect href="/(tabs)/tonight" />;
}
