import { Stack, useLocalSearchParams, useRouter } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { Pressable, ScrollView, Text, View } from "react-native";
import { api, ApiError } from "../src/api";
import { BortleChip } from "../src/BortleChip";
import { bestText, bestWindow, combinedCloud, msToMph, nightVerdict, rateHour, toFive, type Rate, type RatedHour } from "../src/skyRating";
import { colors, font, type } from "../src/theme";
import { Icon } from "../src/v5/ui";
import { withV5 } from "../src/v5/withV5";

type Hour = RatedHour & { cloud: number | null; seeing: number | null; dew: string | null; date: string; why: string };
type Night = { date: string; label: string; hours: Hour[] };

const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

function SkyChecker() {
  const router = useRouter();
  const params = useLocalSearchParams<{ party?: string }>();
  const [body, setBody] = useState<any>(null);
  const [error, setError] = useState("");
  const [needsLocation, setNeedsLocation] = useState(false);
  const [red, setRed] = useState(false);
  const [day, setDay] = useState(0);
  const party = params.party;
  useEffect(() => {
    // No party: the forecast at the location saved on your profile (same backend forecast as a party's).
    api(party ? `/api/parties/${party}/sky/forecast?nights=4` : "/api/me/sky/forecast?nights=4").then(setBody).catch((e) => {
      // 422 = no location saved yet (yours or the party's): ask for one instead of a dead "unavailable".
      if (e instanceof ApiError && e.status === 422) { setNeedsLocation(true); return; }
      setError(e instanceof Error ? e.message : "Could not load the forecast.");
    });
  }, [party]);
  const nights = useMemo(() => (body ? groupNights(body) : []), [body]);
  const night = nights[day] || nights[0];
  const hours = night?.hours || [];
  const win = bestWindow(hours, true);
  const verdict = hours.length ? nightVerdict(hours) : null;
  const down = body && (body.source_status?.open_meteo !== "ok" || body.source_status?.["7timer"] !== "ok");
  const ink = red ? "#FF0000" : colors.ink;
  const muted = red ? "#C00000" : colors.ink3;
  const dewHours = hours.filter((h) => h.dew === "m" || h.dew === "n");
  return (
    <ScrollView style={{ flex: 1, backgroundColor: red ? "#000" : "transparent" }} contentContainerStyle={{ padding: 16, paddingBottom: 48 }}>
      <Stack.Screen options={{ title: "Sky Checker", headerStyle: { backgroundColor: red ? "#000" : colors.bg }, headerTintColor: ink }} />
      <Pressable onPress={() => router.back()} testID="sky-back" style={{ flexDirection: "row", alignItems: "center", gap: 4 }}>
        <Icon name="back" size={16} color={red ? "#FF0000" : colors.acc} />
        <Text style={{ color: red ? "#FF0000" : colors.acc, fontFamily: font.b }}>Tonight</Text>
      </Pressable>
      <Text style={[type.label, { color: muted, marginTop: 10 }]}>SKY</Text>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <Text style={[type.h1, { color: ink, flex: 1 }]}>Sky Checker</Text>
        <Pressable onPress={() => setRed((v) => !v)} testID="sky-red"><Text style={{ color: muted, fontFamily: font.b }}>{red ? "Color" : "Red night"}</Text></Pressable>
      </View>
      {body?.location ? (
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 6 }}>
          {body.site?.bortle || body.location.bortle ? <BortleChip bortle={body.site?.bortle || body.location.bortle} red={red} size="sm" /> : null}
          <Text style={{ color: red ? "#FF0000" : colors.ink2, fontFamily: font.m, fontSize: 13 }}>{body.location.source === "profile" ? "Your saved location" : `${fmt(body.location.latitude, true)} ${fmt(body.location.longitude, false)}`}</Text>
        </View>
      ) : null}
      {body?.generated_at ? (
        <Text testID="sky-sources" style={{ color: muted, fontFamily: font.r, fontSize: 12.5, marginTop: 6 }}>
          Clouds: Open-Meteo ({body.source_status?.open_meteo}) · Seeing & transparency: 7Timer! ({body.source_status?.["7timer"]}) · Moon: computed ({body.source_status?.ephemeris}) · fetched {fetchedText(body)}
        </Text>
      ) : null}
      {error ? <Text style={{ color: red ? "#FF0000" : colors.err, marginTop: 8 }}>{error}</Text> : null}
      {needsLocation ? (
        <View testID="sky-needs-location" style={{ marginTop: 14, padding: 14, borderRadius: 16, backgroundColor: red ? "#000" : colors.surf2, borderWidth: 1, borderColor: red ? "#4D0000" : colors.line }}>
          <Text style={{ color: ink, fontFamily: font.sb }}>Set your location to see the sky forecast</Text>
          <Text style={{ color: muted, fontFamily: font.r, marginTop: 4 }}>The forecast and Bortle class come from where you observe. Your location stays private.</Text>
          <Pressable testID="sky-set-location" onPress={() => router.push("/profile")} style={{ alignSelf: "flex-start", marginTop: 10, paddingVertical: 8, paddingHorizontal: 14, borderRadius: 12, backgroundColor: red ? "#300000" : colors.pri }}>
            <Text style={{ color: red ? "#FF0000" : colors.priInk, fontFamily: font.b }}>Set location on Profile</Text>
          </Pressable>
        </View>
      ) : null}
      {down ? <Text testID="sky-degraded" style={{ color: muted, marginTop: 8 }}>A source is down. Missing seeing or transparency is left out of the rating.</Text> : null}
      {nights.length > 1 ? (
        <View testID="sky-days" style={{ flexDirection: "row", gap: 6, marginTop: 14, backgroundColor: red ? "#0A0000" : colors.glass, borderRadius: 16, padding: 3, borderWidth: 1, borderColor: red ? "#4D0000" : colors.hair }}>
          {nights.slice(0, 4).map((n, i) => {
            const v = n.hours.length ? nightVerdict(n.hours) : null;
            const on = i === day;
            return (
              <Pressable key={n.date} onPress={() => setDay(i)} testID={`sky-day-${i}`} style={{ flex: 1, alignItems: "center", paddingVertical: 6, borderRadius: 13, backgroundColor: on ? (red ? "#1F0000" : "rgba(242,166,94,0.16)") : "transparent", borderWidth: on ? 1 : 0, borderColor: red ? "#FF0000" : "rgba(242,166,94,0.35)" }}>
                <Text style={{ color: on ? ink : muted, fontFamily: font.b, fontSize: 13 }}>{n.label}</Text>
                <Text style={{ color: muted, fontFamily: font.b, fontSize: 10 }}>{v ? v.label : ""}</Text>
              </Pressable>
            );
          })}
        </View>
      ) : null}
      {verdict ? (
        <View style={card(red)} testID="sky-best">
          <Text style={[type.label, { color: muted }]}>BEST TONIGHT</Text>
          <Text style={{ color: ink, fontFamily: font.b, fontSize: 25, lineHeight: 30 }}>{bestText(hours, win) || "none"}</Text>
          <Text style={{ color: red ? "#FF0000" : colors.ink2, fontFamily: font.m, fontSize: 14, marginTop: 2 }}>{verdict.label} · {verdict.go} h go</Text>
          {!win && hours.find((h) => h.why) ? <Text testID="sky-why" style={{ color: muted, fontSize: 13, marginTop: 2 }}>Held back by {hours.find((h) => h.why)!.why}</Text> : null}
          {body?.moon ? <Text numberOfLines={1} style={{ color: muted, marginTop: 4, fontSize: 13 }}>{Math.round((body.moon.illumination || 0) * 100)}% · {body.moon.phase_name}</Text> : null}
        </View>
      ) : null}
      {hours.some((h) => h.targetAlt != null) ? (
        <View style={[card(red), { marginTop: 12 }]} testID="sky-chart">
          <Text style={[type.label, { color: muted }]}>TARGET ALTITUDE</Text>
          <View style={{ height: 96, marginTop: 8, flexDirection: "row", alignItems: "flex-end" }}>
            {hours.map((h) => {
              const alt = Math.max(0, Math.min(60, h.targetAlt || 0));
              return <View key={h.localHour} style={{ flex: 1, marginHorizontal: 1, height: `${(alt / 60) * 100}%`, borderRadius: 2, backgroundColor: red ? (h.rating === "g" ? "#FF0000" : h.rating === "m" ? "#5A0000" : "#1A0000") : (alt >= 30 ? colors.acc : colors.line2) }} />;
            })}
          </View>
          <Text style={{ color: muted, fontSize: 12, marginTop: 6 }}>30° and above is the usable window. Bars are the target altitude each hour.</Text>
        </View>
      ) : null}
      <Text style={[type.label, { color: muted, marginTop: 16, marginBottom: 6 }]}>HOUR BY HOUR</Text>
      {hours.map((h) => (
        <View key={`${h.date}-${h.localHour}`} testID={`hour-${h.localHour}`} style={{ flexDirection: "row", gap: 8, alignItems: "center", paddingVertical: 5, paddingHorizontal: 8, borderRadius: 8, marginBottom: 2, ...rowTone(h.rating, red) }}>
          <Text style={{ width: 58, color: ink, fontFamily: font.sb, fontSize: 13 }}>{label(h.localHour)}</Text>
          <View style={dot(h.rating, red)}>
            {h.rating === "t" ? <View style={{ width: 10, height: 2, backgroundColor: dotInk(h.rating, red) }} /> : <Icon name={h.rating === "n" ? "x" : h.rating === "m" ? "alertc" : "check"} size={12} color={dotInk(h.rating, red)} />}
          </View>
          <Text style={{ color: ink, fontFamily: font.m, fontSize: 13, flex: 1 }}>{h.cloud == null ? "n/a" : `${h.cloud}%`} cloud{h.seeing == null ? "" : ` · see ${h.seeing}`}{h.dew === "n" || h.dew === "m" ? " · dew" : ""}{h.why ? ` · ${h.why}` : ""}</Text>
        </View>
      ))}
      {dewHours.length ? (
        <View testID="sky-dew" style={{ flexDirection: "row", gap: 10, marginTop: 12, padding: 12, borderRadius: 16, backgroundColor: red ? "#000" : colors.warnBg, borderWidth: 1, borderStyle: "dashed", borderColor: red ? "#7A0000" : colors.warn }}>
          <Icon name="drop" size={20} color={red ? "#FF0000" : colors.warn} />
          <View style={{ flex: 1 }}>
            <Text style={{ color: ink, fontFamily: font.b, fontSize: 14 }}>Dew watch</Text>
            <Text style={{ color: muted, fontSize: 13, lineHeight: 18 }}>The dew point is close to the air temperature around {label(dewHours[0].localHour)}. Have the dew heater on.</Text>
          </View>
        </View>
      ) : null}
      {nights.length > 1 ? (
        <View testID="sky-next" style={{ marginTop: 16 }}>
          <Text style={[type.label, { color: muted, marginBottom: 6 }]}>NEXT NIGHTS</Text>
          {nights.filter((_, i) => i !== day).map((n) => {
            const v = nightVerdict(n.hours);
            const w = bestWindow(n.hours, true);
            return (
              <Pressable key={n.date} onPress={() => setDay(nights.indexOf(n))} style={[card(red), { marginTop: 8 }]}>
                <Text style={{ color: ink, fontFamily: font.b, fontSize: 15 }}>{n.label}</Text>
                <Text style={{ color: muted, fontSize: 12, marginTop: 2 }}>{v.label} · {bestText(n.hours, w) || "none"}</Text>
              </Pressable>
            );
          })}
        </View>
      ) : null}
      <Text style={{ color: muted, marginTop: 16, lineHeight: 18, fontSize: 12 }}>
        Weather data by Open-Meteo.com. Seeing and transparency by 7Timer!. Moon and darkness are computed on this device.
      </Text>
    </ScrollView>
  );
}

function card(red: boolean) {
  return { marginTop: 12, padding: 14, borderRadius: 18, backgroundColor: red ? "#0A0000" : colors.glass2, borderWidth: 1, borderColor: red ? "#4D0000" : colors.hair };
}
function rowTone(r: Rate, red: boolean) {
  if (red) {
    if (r === "g") return { backgroundColor: "#3E0000" };
    if (r === "m") return { backgroundColor: "#1C0000" };
    if (r === "n") return { backgroundColor: "#000000", borderWidth: 1, borderColor: "#4D0000" };
    return { backgroundColor: "transparent" };
  }
  if (r === "g") return { backgroundColor: "rgba(110,220,147,0.15)" };
  if (r === "m") return { backgroundColor: "rgba(246,203,98,0.17)" };
  if (r === "n") return { backgroundColor: "rgba(118,131,158,0.14)" };
  return { backgroundColor: "transparent" };
}
function dot(r: Rate, red: boolean) {
  const bg = red ? (r === "g" ? "#FF0000" : r === "m" ? "#5A0000" : "#000000") : (r === "g" ? "rgba(110,220,147,0.15)" : r === "m" ? "rgba(246,203,98,0.17)" : r === "n" ? "rgba(118,131,158,0.14)" : "transparent");
  const border = red ? (r === "g" ? "#FF0000" : r === "m" ? "#C00000" : "#7A0000") : (r === "g" ? "rgba(110,220,147,0.45)" : r === "m" ? "rgba(246,203,98,0.5)" : r === "n" ? "rgba(154,166,191,0.5)" : colors.line2);
  return { width: 22, height: 22, borderRadius: 11, alignItems: "center" as const, justifyContent: "center" as const, backgroundColor: bg, borderWidth: 1.5, borderColor: border, borderStyle: (r === "n" ? "dashed" : "solid") as "dashed" | "solid" };
}
function dotInk(r: Rate, red: boolean) {
  if (red) return r === "g" ? "#000000" : "#FF0000";
  return r === "g" ? "#6EDC93" : r === "m" ? "#F6CB62" : r === "n" ? "#FF7A7A" : colors.ink3;
}
function label(h: number) {
  const hr = ((h % 24) + 24) % 24;
  return `${hr % 12 || 12} ${hr < 12 ? "AM" : "PM"}`;
}
function fmt(v: number, lat: boolean) {
  const hemi = lat ? (v >= 0 ? "N" : "S") : (v >= 0 ? "E" : "W");
  return `${Math.abs(v).toFixed(2)}° ${hemi}`;
}
function groupNights(body: any): Night[] {
  const fallbackOff = body.location?.utc_offset_seconds != null ? body.location.utc_offset_seconds / 3600 : Math.round((body.location?.longitude ?? 0) / 15);
  const want = new Set([18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5]);
  const illum = (body.moon?.illumination ?? 0) * 100;
  const by = new Map<string, Hour[]>();
  for (const h of body.hours || []) {
    const utc = new Date(h.time);
    const offH = h.utc_offset_seconds != null ? h.utc_offset_seconds / 3600 : fallbackOff;
    const shifted = new Date(utc.getTime() + offH * 3600000);
    const local = shifted.getUTCHours();
    if (!want.has(local)) continue;
    const date = shifted.toISOString().slice(0, 10);
    const spreadF = h.temperature_2m != null && h.dew_point_2m != null ? (h.temperature_2m - h.dew_point_2m) * 1.8 : null;
    const cloud = combinedCloud(h.cloud_cover, h.cloud_cover_low, h.cloud_cover_mid, h.cloud_cover_high);
    const rated = rateHour({
      sunAlt: h.sun_altitude_deg, cloud, seeing: toFive(h.seeing), transparency: toFive(h.transparency),
      ignoreSeeing: h.seeing == null, ignoreTransparency: h.transparency == null,
      windMph: h.wind_speed_ms == null ? null : msToMph(h.wind_speed_ms),
      gustMph: h.wind_gusts_ms == null ? null : msToMph(h.wind_gusts_ms),
      spreadF, moonAlt: h.moon_altitude_deg, moonIllumPct: illum,
    });
    const gust = h.wind_gusts_ms == null ? null : Math.round(msToMph(h.wind_gusts_ms));
    const why = rated.rating === "g" || rated.rating === "t" ? "" : rated.reasons.filter((r: string) => r !== "dew-watch").map((r: string) => (r === "wind" ? `wind gusts ${gust ?? "?"} mph` : r)).join(", ");
    const row: Hour = { localHour: local, rating: rated.rating, targetAlt: h.target_altitude_deg, cloud, seeing: toFive(h.seeing), dew: rated.dew, date, why };
    const list = by.get(date) || [];
    list.push(row);
    by.set(date, list);
  }
  const dates = [...by.keys()].sort();
  return dates.map((date, i) => {
    const hours = by.get(date)!.sort((a, b) => ((a.localHour + 6) % 24) - ((b.localHour + 6) % 24));
    const dt = new Date(`${date}T12:00:00Z`);
    return { date, hours, label: i === 0 ? "Tonight" : DOW[dt.getUTCDay()] };
  });
}

export default withV5(SkyChecker, { art: "app" });

/** When the sources were read: the forecast time minus the cache age, in this device's time. */
function fetchedText(body: any): string {
  const at = Date.parse(body.generated_at) - (Number(body.cache_age_s) || 0) * 1000;
  return Number.isFinite(at) ? new Date(at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—";
}
