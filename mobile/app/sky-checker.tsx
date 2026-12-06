import { Stack, useLocalSearchParams, useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Pressable, ScrollView, Text, View } from "react-native";
import { api } from "../src/api";
import { BortleChip } from "../src/BortleChip";
import { bestText, bestWindow, combinedCloud, msToMph, nightVerdict, RATE_WORD, rateHour, toFive, type Rate, type RatedHour } from "../src/skyRating";
import { colors, font } from "../src/theme";
import { withV5 } from "../src/v5/withV5";

function SkyChecker() {
  const router = useRouter();
  const params = useLocalSearchParams<{ party?: string }>();
  const [body, setBody] = useState<any>(null);
  const [error, setError] = useState("");
  const [red, setRed] = useState(false);
  const party = params.party;
  useEffect(() => {
    if (!party) { setError("Open Sky Checker from a party, or set a party site."); return; }
    api(`/api/parties/${party}/sky/forecast?nights=3`).then(setBody).catch((e) => setError(e instanceof Error ? e.message : "Could not load the forecast."));
  }, [party]);
  const hours = body ? mapHours(body) : [];
  const win = bestWindow(hours, true);
  const verdict = hours.length ? nightVerdict(hours) : null;
  const down = body && (body.source_status?.open_meteo !== "ok" || body.source_status?.["7timer"] !== "ok");
  return (
    <ScrollView style={{ flex: 1, backgroundColor: red ? "#000" : "transparent" }} contentContainerStyle={{ padding: 16, paddingBottom: 40 }}>
      <Stack.Screen options={{ title: "Sky Checker", headerStyle: { backgroundColor: red ? "#000" : colors.bg }, headerTintColor: red ? "#FF0000" : colors.ink }} />
      <Pressable onPress={() => router.back()} testID="sky-back"><Text style={{ color: colors.acc, fontFamily: font.b }}>Tonight</Text></Pressable>
      <Text style={{ color: red ? "#FF0000" : colors.pri, fontFamily: font.b, letterSpacing: 1, marginTop: 8 }}>SKY</Text>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <Text style={{ color: red ? "#FF0000" : colors.ink, fontSize: 30, fontFamily: font.b, flex: 1 }}>Sky Checker</Text>
        <Pressable onPress={() => setRed((v) => !v)} testID="sky-red"><Text style={{ color: colors.ink3 }}>{red ? "Color" : "Red night"}</Text></Pressable>
      </View>
      {body?.location ? (
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 6 }}>
          {body.site?.bortle || body.location.bortle ? <BortleChip bortle={body.site?.bortle || body.location.bortle} red={red} size="md" /> : null}
          <Text style={{ color: red ? "#FF0000" : colors.ink2 }}>{fmt(body.location.latitude, true)} {fmt(body.location.longitude, false)}</Text>
        </View>
      ) : null}
      {error ? <Text style={{ color: colors.err, marginTop: 8 }}>{error}</Text> : null}
      {down ? <Text testID="sky-degraded" style={{ color: colors.warn, marginTop: 8 }}>A source is down. Missing seeing or transparency is left out of the rating.</Text> : null}
      {verdict ? (
        <View style={card(red)} testID="sky-best">
          <Text style={{ color: colors.ink3, fontFamily: font.b, fontSize: 11 }}>BEST TONIGHT</Text>
          <Text style={{ color: red ? "#FF0000" : colors.ink, fontFamily: font.b, fontSize: 22 }}>{bestText(hours, win) || "none"} · {verdict.label}</Text>
          {body?.moon ? <Text style={{ color: red ? "#C00000" : colors.ink2, marginTop: 4 }}>{Math.round((body.moon.illumination || 0) * 100)}% {body.moon.phase_name} · {body.moon.rise ? `rises ${body.moon.rise}` : "moon"}</Text> : null}
        </View>
      ) : null}
      {hours.map((h) => (
        <View key={h.localHour} testID={`hour-${h.localHour}`} style={{ flexDirection: "row", gap: 8, paddingVertical: 6, borderBottomWidth: 1, borderColor: red ? "#4D0000" : colors.line }}>
          <Text style={{ width: 64, color: red ? "#FF0000" : colors.ink, fontFamily: font.sb }}>{label(h.localHour)}</Text>
          <Text style={{ width: 48, color: tone(h.rating, red), fontFamily: font.b }}>{RATE_WORD[h.rating]}</Text>
          <Text style={{ color: red ? "#FF0000" : colors.ink2, flex: 1 }}>{h.cloud == null ? "n/a" : `${h.cloud}%`} cloud{h.seeing == null ? "" : ` · see ${h.seeing}`}{h.dew === "n" || h.dew === "m" ? " · dew" : ""}</Text>
        </View>
      ))}
      <Text style={{ color: colors.ink3, marginTop: 16, lineHeight: 18 }}>
        Weather data by Open-Meteo.com. Seeing and transparency by 7Timer!. Moon and darkness are computed on this device.
      </Text>
    </ScrollView>
  );
}

function card(red: boolean) {
  return { marginTop: 12, padding: 14, borderRadius: 16, backgroundColor: red ? "#0A0000" : colors.glass2, borderWidth: 1, borderColor: red ? "#4D0000" : colors.hair };
}
function tone(r: Rate, red: boolean) {
  if (red) return "#FF0000";
  return r === "g" ? "#6EDC93" : r === "m" ? colors.warn : r === "n" ? colors.err : colors.ink3;
}
function label(h: number) {
  const hr = ((h % 24) + 24) % 24;
  return `${hr % 12 || 12} ${hr < 12 ? "AM" : "PM"}`;
}
function fmt(v: number, lat: boolean) {
  const hemi = lat ? (v >= 0 ? "N" : "S") : (v >= 0 ? "E" : "W");
  return `${Math.abs(v).toFixed(2)}° ${hemi}`;
}
function mapHours(body: any): (RatedHour & { cloud: number | null; seeing: number | null; dew: string | null })[] {
  const off = Math.round((body.location?.longitude ?? 0) / 15);
  const want = new Set([18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5]);
  const illum = (body.moon?.illumination ?? 0) * 100;
  const out = [];
  for (const h of body.hours || []) {
    const local = (new Date(h.time).getUTCHours() + off + 24) % 24;
    if (!want.has(local)) continue;
    const spreadF = h.temperature_2m != null && h.dew_point_2m != null ? (h.temperature_2m - h.dew_point_2m) * 1.8 : null;
    const cloud = combinedCloud(h.cloud_cover, h.cloud_cover_low, h.cloud_cover_mid, h.cloud_cover_high);
    const rated = rateHour({
      sunAlt: h.sun_altitude_deg, cloud, seeing: toFive(h.seeing), transparency: toFive(h.transparency),
      ignoreSeeing: h.seeing == null, ignoreTransparency: h.transparency == null,
      windMph: h.wind_speed_ms == null ? null : msToMph(h.wind_speed_ms),
      gustMph: h.wind_gusts_ms == null ? null : msToMph(h.wind_gusts_ms),
      spreadF, moonAlt: h.moon_altitude_deg, moonIllumPct: illum,
    });
    out.push({ localHour: local, rating: rated.rating, targetAlt: h.target_altitude_deg, cloud, seeing: toFive(h.seeing), dew: rated.dew });
  }
  out.sort((a, b) => ((a.localHour + 6) % 24) - ((b.localHour + 6) % 24));
  return out;
}

export default withV5(SkyChecker, { art: "app" });
