import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Pressable, Text, View } from "react-native";
import { api } from "./api";
import { BortleChip } from "./BortleChip";
import { bestText, bestWindow, cToF, combinedCloud, msToMph, nightVerdict, rateHour, toFive, type RatedHour } from "./skyRating";
import { colors, font } from "./theme";
import { phone } from "./phoneTokens";
import { useAppearance } from "./Appearance";

/** Tonight's sky summary. Tap opens Sky Checker. SPEC entry point. */
export function TonightSkyCard({ partyId, narrowband = false }: { partyId?: number | null; narrowband?: boolean }) {
  const router = useRouter();
  useAppearance();
  const [line, setLine] = useState("Loading tonight's sky…");
  const [bortle, setBortle] = useState<number | null>(null);
  const [moon, setMoon] = useState("");
  useEffect(() => {
    if (!partyId) { setLine("Set a party site to see tonight's sky."); return; }
    let live = true;
    api(`/api/parties/${partyId}/sky/forecast?nights=1`).then((body) => {
      if (!live) return;
      const hours = mapHours(body, narrowband);
      const win = bestWindow(hours, true);
      const v = nightVerdict(hours);
      setLine(`${bestText(hours, win) || "No clear window"} · ${v.label}`);
      setMoon(body.moon ? `${Math.round((body.moon.illumination || 0) * 100)}% ${body.moon.phase_name || ""}` : "");
      setBortle(body.location?.bortle ?? null);
    }).catch(() => { if (live) setLine("Sky forecast unavailable."); });
    return () => { live = false; };
  }, [partyId, narrowband]);
  return (
    <Pressable testID="tonights-sky" accessibilityRole="button" accessibilityLabel="Tonight's sky"
      onPress={() => router.push({ pathname: "/sky-checker", params: partyId ? { party: String(partyId) } : {} })}
      style={{ backgroundColor: phone.surface, borderRadius: 12, padding: 14, marginTop: 12, borderWidth: 1, borderColor: phone.line }}>
      <Text style={{ color: phone.muted, fontFamily: font.b, fontSize: 11, letterSpacing: 0.6 }}>TONIGHT'S SKY</Text>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 6 }}>
        <Text style={{ color: colors.ink, fontFamily: font.b, fontSize: 18, flex: 1 }}>{line}</Text>
        {bortle != null ? <BortleChip bortle={bortle} size="md" /> : null}
      </View>
      {moon ? <Text style={{ color: colors.ink2, marginTop: 4, fontFamily: font.r }}>{moon}</Text> : null}
    </Pressable>
  );
}

function mapHours(body: any, narrowband: boolean): RatedHour[] {
  const lon = body.location?.longitude ?? 0;
  const off = Math.round(lon / 15);
  const want = new Set([18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5]);
  const illum = (body.moon?.illumination ?? 0) * 100;
  const out: RatedHour[] = [];
  for (const h of body.hours || []) {
    const utc = new Date(h.time).getUTCHours();
    const local = (utc + off + 24) % 24;
    if (!want.has(local)) continue;
    const spreadF = h.temperature_2m != null && h.dew_point_2m != null ? (h.temperature_2m - h.dew_point_2m) * 1.8 : null;
    const cloud = combinedCloud(h.cloud_cover, h.cloud_cover_low, h.cloud_cover_mid, h.cloud_cover_high);
    const seeing = h.seeing == null ? null : (h.seeing <= 5 && h.seeing >= 1 && h.transparency != null ? toFive(h.seeing) : toFive(h.seeing));
    const rated = rateHour({
      sunAlt: h.sun_altitude_deg, cloud, seeing, transparency: toFive(h.transparency),
      ignoreSeeing: h.seeing == null, ignoreTransparency: h.transparency == null,
      windMph: h.wind_speed_ms == null ? null : msToMph(h.wind_speed_ms),
      gustMph: h.wind_gusts_ms == null ? null : msToMph(h.wind_gusts_ms),
      spreadF, moonAlt: h.moon_altitude_deg, moonIllumPct: illum, narrowband,
    });
    out.push({ localHour: local, rating: rated.rating, targetAlt: h.target_altitude_deg, tempF: h.temperature_2m == null ? null : cToF(h.temperature_2m) });
  }
  out.sort((a, b) => ((a.localHour + 6) % 24) - ((b.localHour + 6) % 24));
  return out;
}
