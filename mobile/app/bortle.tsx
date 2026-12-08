// Bortle at your saved location from the light-pollution atlas (backend/app/light_pollution.py): zone, SQM, class,
// source and fetch time. Nothing is made up: when the atlas can't be read, the screen says so.
import { useEffect, useState } from "react";
import { Pressable, ScrollView, Text, View } from "react-native";
import { router } from "expo-router";
import { api, ApiError } from "../src/api";
import { colors, font, type } from "../src/theme";
import { withV5 } from "../src/v5/withV5";

type LP = { zone: string; lpi: number; sqm: number; bortle: number; source: string; source_url: string; fetched_at: string; note: string };

const CLASS_NAME: Record<number, string> = {
  1: "Excellent dark sky", 2: "Typical truly dark sky", 3: "Rural sky", 4: "Rural/suburban transition", 5: "Suburban sky",
  6: "Bright suburban sky", 7: "Suburban/urban transition", 8: "City sky", 9: "Inner-city sky",
};

function BortleScreen() {
  const [lp, setLp] = useState<LP | null>(null);
  const [error, setError] = useState("");
  const [needsLocation, setNeedsLocation] = useState(false);
  useEffect(() => {
    api("/api/me/light-pollution").then((b) => (b && b.available === false ? setError("The light-pollution atlas is not reachable right now. Try again in a minute.") : setLp(b))).catch((e) => (e instanceof ApiError && e.status === 422) ? setNeedsLocation(true) : setError(e instanceof Error ? e.message : "Could not read the light-pollution atlas."));
  }, []);
  return (
    <ScrollView style={{ flex: 1, backgroundColor: colors.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 48 }}>
      <Text style={[type.label, { color: colors.ink3, marginTop: 10 }]}>LIGHT POLLUTION</Text>
      <Text style={[type.h1, { color: colors.ink }]}>Bortle</Text>
      <Text style={{ color: colors.ink2, fontFamily: font.m, fontSize: 13, marginTop: 4 }}>Your saved location</Text>
      {error ? <Text testID="bortle-error" style={{ color: colors.err, marginTop: 14, fontFamily: font.r }}>{error}</Text> : null}
      {needsLocation ? (
        <View testID="bortle-needs-location" style={{ marginTop: 14, padding: 14, borderRadius: 16, backgroundColor: colors.surf2, borderWidth: 1, borderColor: colors.line }}>
          <Text style={{ color: colors.ink, fontFamily: font.sb }}>Set your location to see your Bortle class</Text>
          <Pressable testID="bortle-set-location" onPress={() => router.push("/profile")} style={{ alignSelf: "flex-start", marginTop: 10, paddingVertical: 8, paddingHorizontal: 14, borderRadius: 12, backgroundColor: colors.pri }}>
            <Text style={{ color: colors.priInk, fontFamily: font.b }}>Set location on Profile</Text>
          </Pressable>
        </View>
      ) : null}
      {!lp && !error && !needsLocation ? <Text style={{ color: colors.ink2, marginTop: 14 }}>Reading the atlas…</Text> : null}
      {lp ? (
        <>
          <View style={{ flexDirection: "row", gap: 12, marginTop: 16 }}>
            <View testID="bortle-class" style={{ flex: 1, backgroundColor: colors.surf2, borderRadius: 18, borderWidth: 1, borderColor: colors.line, padding: 16 }}>
              <Text style={[type.label, { color: colors.ink3 }]}>BORTLE CLASS</Text>
              <Text style={{ color: colors.pri2, fontFamily: font.xb, fontSize: 56, lineHeight: 62 }}>{lp.bortle}</Text>
              <Text style={{ color: colors.ink, fontFamily: font.sb }}>{CLASS_NAME[lp.bortle] ?? ""}</Text>
            </View>
            <View testID="bortle-sqm" style={{ flex: 1, backgroundColor: colors.surf2, borderRadius: 18, borderWidth: 1, borderColor: colors.line, padding: 16 }}>
              <Text style={[type.label, { color: colors.ink3 }]}>SKY QUALITY (SQM)</Text>
              <Text style={{ color: colors.ink, fontFamily: font.xb, fontSize: 40, lineHeight: 62 }}>{lp.sqm.toFixed(2)}</Text>
              <Text style={{ color: colors.ink2, fontFamily: font.r }}>mag/arcsec² at zenith</Text>
            </View>
          </View>
          <View style={{ backgroundColor: colors.surf, borderRadius: 16, borderWidth: 1, borderColor: colors.line, padding: 14, marginTop: 12 }}>
            <Text style={{ color: colors.ink, fontFamily: font.sb }}>Atlas zone {lp.zone} · light pollution index {lp.lpi}</Text>
            <Text testID="bortle-source" style={{ color: colors.ink2, fontFamily: font.r, fontSize: 13, marginTop: 6 }}>Source: {lp.source}</Text>
            <Text style={{ color: colors.ink2, fontFamily: font.r, fontSize: 13 }}>{lp.source_url}</Text>
            <Text style={{ color: colors.ink2, fontFamily: font.r, fontSize: 13 }}>Atlas tile fetched {new Date(lp.fetched_at).toLocaleString()}</Text>
            <Text style={{ color: colors.ink3, fontFamily: font.r, fontSize: 12.5, marginTop: 6 }}>{lp.note}</Text>
          </View>
        </>
      ) : null}
    </ScrollView>
  );
}

export default withV5(BortleScreen, { art: "app" });
