import { Link, useFocusEffect, useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Platform, Pressable, ScrollView, StyleSheet, Switch, Text, TextInput, View } from "react-native";
import { api, ApiError, getServer, isSameOriginWeb, setServer, setToken } from "./api";
import { COPYRIGHT_SHORT, PUBLISHER, SUPPORT_EMAIL, WEBSITE_HOST } from "./branding";
import { parseCoord } from "./settingsCoords";
import { colors, font } from "./theme";
import { withV5 } from "./v5/withV5";
import { readArrivalMuted, writeArrivalMuted } from "./subArrival";
import { saveObservingLocation } from "./observingLocation";
import { clearForecastCache } from "./skyForecast";
import { AppearanceSegmented } from "./Appearance";
import { markSplashAfterSignOut } from "./splashIntro";
import { useNightMode } from "./NightMode";
import { themedSheet } from "./themedStyles";

type MeUser = {
  display_name?: string;
  email?: string;
  latitude?: number | null;
  longitude?: number | null;
  bortle?: number | null;
};

function nightOn() {
  try {
    const doc = (globalThis as { document?: Document }).document;
    if (doc?.documentElement.classList.contains("night")) return true;
    return doc?.defaultView?.localStorage.getItem("sp-night") === "1";
  } catch { return false; }
}

function applyNight(next: boolean) {
  try {
    const doc = (globalThis as { document?: Document }).document;
    doc?.defaultView?.localStorage.setItem("sp-night", next ? "1" : "0");
    doc?.documentElement.classList.toggle("night", next);
  } catch { /* keep the view usable */ }
}

function PhoneSettings() {
  const router = useRouter();
  const nightMode = useNightMode();
  const [user, setUser] = useState<MeUser | null>(null);
  const [error, setError] = useState("");
  const [lat, setLat] = useState("");
  const [lon, setLon] = useState("");
  const [locationNote, setLocationNote] = useState("");
  const [server, setServerValue] = useState("");
  const [serverNote, setServerNote] = useState("");
  const [night, setNight] = useState(false);
  const [arrivalMuted, setArrivalMuted] = useState(false);
  const [advanced, setAdvanced] = useState(false);
  const sameOrigin = isSameOriginWeb();
  const canNight = true;

  const load = useCallback(async () => {
    setNight(nightMode.night || nightOn());
    setArrivalMuted(readArrivalMuted());
    if (!sameOrigin) getServer().then(setServerValue).catch(() => {});
    try {
      const body = await api("/api/me");
      const next = (body?.user || null) as MeUser | null;
      setUser(next);
      setLat(next?.latitude != null ? String(next.latitude) : "");
      setLon(next?.longitude != null ? String(next.longitude) : "");
      setError("");
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) {
        router.replace("/login");
        return;
      }
      setError(failure instanceof Error ? failure.message : "Could not load settings.");
    }
  }, [router, sameOrigin]);

  useFocusEffect(useCallback(() => { void load(); }, [load]));

  async function saveLocation() {
    const latitude = parseCoord(lat, -90, 90);
    const longitude = parseCoord(lon, -180, 180);
    if ("error" in latitude) { setLocationNote(latitude.error); return; }
    if ("error" in longitude) { setLocationNote(longitude.error); return; }
    try {
      await saveObservingLocation({ label: "Saved site", latitude: latitude.value, longitude: longitude.value, source: "profile" });
      clearForecastCache();
      setLocationNote("Saved");
      await load();
    } catch (failure) {
      setLocationNote(failure instanceof Error ? failure.message : "Could not save location.");
    }
  }

  async function saveServer() {
    await setServer(server.trim());
    setServerNote("Saved");
  }

  async function signOut() {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    await setToken(null);
    try { await markSplashAfterSignOut(); } catch { /* splash replay is optional */ }
    router.replace("/");
  }

  return (
    <ScrollView style={s.screen} contentContainerStyle={s.content} testID="phone-settings">
      <Text style={s.title}>Settings</Text>
      <Text style={s.lead}>Account, observing site, display, and connection for this device.</Text>
      {error ? <Text style={s.err}>{error}</Text> : null}

      <View style={s.card} testID="settings-account">
        <Text style={s.kicker}>ACCOUNT & PROFILE</Text>
        <Text style={s.name}>{user?.display_name || "Signed in"}</Text>
        <Text style={s.muted}>{user?.email || "Open Profile for rigs and your avatar."}</Text>
        <Link href="/profile" asChild>
          <Pressable style={s.button} accessibilityRole="button"><Text style={s.buttonText}>Open Profile</Text></Pressable>
        </Link>
      </View>

      <View style={s.card} testID="settings-location">
        <Text style={s.kicker}>OBSERVING LOCATION</Text>
        <Text style={s.muted}>Used for sky forecasts and nearby parties. Only you see these coordinates.</Text>
        <Text style={s.label}>Latitude</Text>
        <TextInput style={s.input} value={lat} onChangeText={(value) => { setLat(value); setLocationNote(""); }} keyboardType="numbers-and-punctuation" placeholder="e.g. 40.7" placeholderTextColor={colors.ink3} testID="settings-latitude" />
        <Text style={s.label}>Longitude</Text>
        <TextInput style={s.input} value={lon} onChangeText={(value) => { setLon(value); setLocationNote(""); }} keyboardType="numbers-and-punctuation" placeholder="e.g. -74.0" placeholderTextColor={colors.ink3} testID="settings-longitude" />
        <Pressable style={s.primary} onPress={() => void saveLocation()} testID="settings-save-location">
          <Text style={s.primaryText}>Save location</Text>
        </Pressable>
        {locationNote ? <Text style={locationNote === "Saved" ? s.ok : s.err}>{locationNote}</Text> : null}
      </View>

      <View style={s.card} testID="settings-host">
        <Text style={s.kicker}>HOST & CONNECTION / RIG SETTINGS</Text>
        <Text style={s.muted}>Rigs, ASIAIR pairing, and the server this app talks to.</Text>
        <Link href="/profile/rig" asChild>
          <Pressable style={s.button}><Text style={s.buttonText}>Rig settings</Text></Pressable>
        </Link>
        <Link href="/asiair" asChild>
          <Pressable style={s.button}><Text style={s.buttonText}>My Equipment</Text></Pressable>
        </Link>
        {!sameOrigin ? (
          <>
            <Text style={s.label}>Star Party server</Text>
            <TextInput style={s.input} autoCapitalize="none" value={server} onChangeText={setServerValue} testID="settings-server" />
            <Pressable style={s.button} onPress={() => void saveServer()} testID="settings-save-server">
              <Text style={s.buttonText}>Save server</Text>
            </Pressable>
            {serverNote ? <Text style={s.ok}>{serverNote}</Text> : null}
          </>
        ) : <Text style={s.muted}>This window talks to the Star Party server that served it.</Text>}
      </View>

      <View style={s.card} testID="settings-display">
        <Text style={s.kicker}>DISPLAY PREFERENCES</Text>
        <Text style={s.name}>Appearance</Text>
        <Text style={s.muted}>System follows this device. Light and Dark stay until you change them. Red night mode stays a separate switch.</Text>
        <View style={{ marginTop: 10, marginBottom: 8 }}>
          <AppearanceSegmented />
        </View>
        {canNight ? (
          <View style={s.row}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={s.name}>Red night mode</Text>
              <Text style={s.muted}>Keeps the screen dark-adapted. Full color stays the default.</Text>
            </View>
            <View style={s.switchHit}>
              <Switch
                testID="settings-night-mode"
                value={night}
                onValueChange={(next) => { nightMode.setNight(next); applyNight(next); setNight(next); }}
                trackColor={{ false: colors.line, true: colors.pri }}
                accessibilityRole="switch"
                accessibilityLabel="Red night mode"
                accessibilityState={{ checked: night }}
              />
            </View>
          </View>
        ) : <Text style={s.muted}>Display stays in the Star Party dark theme on this phone.</Text>}
        <View style={s.row}>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={s.name}>Live sub toasts</Text>
            <Text style={s.muted}>A quiet banner when a member's accepted sub lands. Turn off for zero toasts.</Text>
          </View>
          <View style={s.switchHit}>
            <Switch
              testID="settings-arrival-toasts"
              value={!arrivalMuted}
              onValueChange={(on) => { writeArrivalMuted(!on); setArrivalMuted(!on); }}
              trackColor={{ false: colors.line, true: colors.pri }}
              accessibilityRole="switch"
              accessibilityLabel="Live sub toasts"
              accessibilityState={{ checked: !arrivalMuted }}
            />
          </View>
        </View>
      </View>

      <View style={s.card} testID="settings-tools">
        <Text style={s.kicker}>OBSERVING TOOLS</Text>
        <Link href="/(tabs)/tonight" asChild><Pressable style={s.button}><Text style={s.buttonText}>Tonight</Text></Pressable></Link>
        <Link href="/sky" asChild><Pressable style={s.button}><Text style={s.buttonText}>Sky</Text></Pressable></Link>
        <Link href="/sky-checker" asChild><Pressable style={s.button}><Text style={s.buttonText}>Bortle / Sky Checker</Text></Pressable></Link>
      </View>

      <View style={s.card} testID="settings-about">
        <Text style={s.kicker}>SESSION & SIGN OUT</Text>
        <Text style={s.muted}>{user?.bortle != null ? `Sky class · Bortle ${user.bortle}` : "Sky class is not set yet."}</Text>
        <Pressable style={s.button} onPress={() => void signOut()} testID="settings-sign-out">
          <Text style={s.buttonText}>Sign Out</Text>
        </Pressable>
      </View>

      <View style={s.card} testID="settings-legal">
        <Text style={s.kicker}>ABOUT & LEGAL</Text>
        <Text style={s.name}>{PUBLISHER}</Text>
        <Text style={s.muted}>{COPYRIGHT_SHORT}</Text>
        <Text style={s.muted}>{WEBSITE_HOST}</Text>
        <Text style={s.muted}>{SUPPORT_EMAIL}</Text>
      </View>

      <Pressable style={s.advanced} onPress={() => setAdvanced((open) => !open)} testID="settings-advanced">
        <Text style={s.buttonText}>{advanced ? "Hide Advanced" : "Advanced"}</Text>
      </Pressable>
      {advanced ? (
        <View style={s.card}>
          <Text style={s.muted}>Diagnostics for this device. Host keys and saved coordinates stay off this screen.</Text>
          <Text style={s.muted}>Night mode stored · {night ? "On" : "Off"}</Text>
          <Text style={s.muted}>Location saved · {user?.latitude != null && user?.longitude != null ? "Yes" : "No"}</Text>
        </View>
      ) : null}
    </ScrollView>
  );
}

const s = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: "transparent" },
  content: { padding: 20, paddingBottom: 48, width: "100%", maxWidth: "100%" },
  title: { color: colors.ink, fontSize: 28, lineHeight: 34, fontFamily: font.b, fontWeight: "700", textAlign: "left" },
  lead: { color: colors.muted, fontFamily: font.r, marginTop: 6, marginBottom: 8, lineHeight: 20 },
  card: { backgroundColor: colors.surf, borderRadius: 12, borderWidth: StyleSheet.hairlineWidth, borderColor: colors.line, padding: 16, marginTop: 12, width: "100%" },
  kicker: { color: colors.muted, fontFamily: font.sb, fontSize: 11, fontWeight: "600", letterSpacing: 0.6, marginBottom: 8, textTransform: "uppercase" },
  name: { color: colors.ink, fontSize: 17, fontFamily: font.b },
  muted: { color: colors.muted, fontFamily: font.r, marginTop: 6, lineHeight: 20 },
  label: { color: colors.ink3, fontFamily: font.b, fontSize: 12, marginTop: 12, marginBottom: 6, letterSpacing: 0.4 },
  input: { backgroundColor: colors.field, color: colors.ink, borderColor: colors.fieldLine, borderWidth: StyleSheet.hairlineWidth, borderRadius: 10, paddingHorizontal: 12, minHeight: 44, fontFamily: font.r, fontSize: 16 },
  button: { minHeight: 44, alignItems: "flex-start", justifyContent: "center", marginTop: 4, paddingHorizontal: 0, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.hair },
  buttonText: { color: colors.ink, fontFamily: font.sb, fontSize: 16 },
  primary: { height: 32, borderRadius: 16, backgroundColor: colors.pri, alignItems: "center", justifyContent: "center", marginTop: 12, alignSelf: "flex-start", paddingHorizontal: 16 },
  primaryText: { color: colors.priInk, fontFamily: font.b, fontSize: 14 },
  row: { flexDirection: "row", alignItems: "center", gap: 12, marginTop: 4 },
  switchHit: { minWidth: 44, minHeight: 28, alignItems: "center", justifyContent: "center" },
  advanced: { minHeight: 44, marginTop: 16, alignItems: "flex-start", justifyContent: "center" },
  ok: { color: colors.acc, fontFamily: font.sb, marginTop: 8 },
  err: { color: colors.err, fontFamily: font.r, marginTop: 8 },
}));

export default withV5(PhoneSettings, { art: "app", top: true });
