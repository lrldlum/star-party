// Unauthenticated / always shows the epic Home + Login page. A stored session restores into Connect
// without waiting on the API, so a dead host cannot leave a blank navy screen.
import { Redirect } from "expo-router";
import { useEffect, useState } from "react";
import { View } from "react-native";
import { isDesktopHostShell } from "../src/hosting";
import { StarboardHome } from "../src/Starboard";
import { EpicHomeLogin } from "../src/EpicHomeLogin";
import { hasValidSession, restoreStartupSession, startupDestination } from "../src/session";
import { colors } from "../src/theme";

export default function Welcome() {
  const [ready, setReady] = useState(false);
  const [authed, setAuthed] = useState(false);
  useEffect(() => {
    let cancelled = false;
    void restoreStartupSession().then((session) => {
      if (cancelled) return;
      setAuthed(session.authed);
      setReady(true);
      if (!session.authed) return;
      void hasValidSession().then((ok) => {
        if (!cancelled && !ok) setAuthed(false);
      }).catch(() => { /* offline: stay on Connect */ });
    }).catch(() => {
      if (cancelled) return;
      setAuthed(false);
      setReady(true);
    });
    return () => { cancelled = true; };
  }, []);
  if (!ready) return <View style={{ flex: 1, backgroundColor: colors.bg }} />;
  if (startupDestination(authed, isDesktopHostShell()) === "login") return <EpicHomeLogin initialMode="signin" />;
  return startupDestination(authed, isDesktopHostShell()) === "desktop" ? <StarboardHome /> : <Redirect href="/connect" />;
}
