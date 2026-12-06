import { useState } from "react";
import { Pressable, Text, TextInput, View } from "react-native";
import { api } from "./api";
import { BortleChip } from "./BortleChip";
import { BORTLE_CLASS, bortleFromSqm, sourceLabel } from "./bortleScale";
import { colors, font } from "./theme";
import { Icon } from "./v5/ui";

type UserSky = {
  display_name?: string;
  bortle?: number | null; bortle_source?: string | null; bortle_manual?: number | null;
  sqm?: number | null; estimated_bortle?: number | null; class_name?: string | null; nelm?: string | null;
  latitude?: number | null; longitude?: number | null;
};

/** Profile card. SQM beats a manual pick, which beats the location estimate. */
export function BortleEditor({ user, onChange, testID = "bortle-editor" }: { user: UserSky; onChange: (u: UserSky) => void; testID?: string }) {
  const [sqmText, setSqmText] = useState(user.sqm != null ? String(user.sqm) : "");
  const [msg, setMsg] = useState("");
  const source = user.bortle_source || "estimated";
  const info = user.bortle ? BORTLE_CLASS[user.bortle] : null;
  async function patch(body: Record<string, unknown>) {
    try {
      const res = await api("/api/me", { method: "PATCH", body: JSON.stringify(body) });
      onChange(res.user);
      setMsg("");
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Could not save.");
    }
  }
  return (
    <View testID={testID} style={{ backgroundColor: colors.glass2, borderRadius: 16, borderWidth: 1, borderColor: colors.hair, padding: 14, marginTop: 12 }}>
      <View style={{ flexDirection: "row", justifyContent: "space-between" }}>
        <Text style={{ color: colors.ink3, fontFamily: font.b, fontSize: 11, letterSpacing: 1 }}>SKY DARKNESS</Text>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 4 }}>
          <Icon name={source === "manual" ? "pencil" : source === "sqm" ? "gauge" : "pin"} size={13} color={source === "manual" ? colors.pri : source === "sqm" ? colors.acc : colors.ink3} />
          <Text style={{ color: source === "manual" ? colors.pri : source === "sqm" ? colors.acc : colors.ink2, fontFamily: font.b, fontSize: 12 }}>{sourceLabel(source)}</Text>
        </View>
      </View>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 12, marginTop: 8 }}>
        <BortleChip bortle={user.bortle} source={source} size="lg" testID={`${testID}-chip`} />
        <View style={{ flex: 1 }}>
          <Text style={{ color: colors.ink, fontFamily: font.b, fontSize: 20 }}>Bortle {user.bortle ?? "–"}</Text>
          <Text style={{ color: colors.ink2, fontFamily: font.r }}>{info?.name || user.class_name || "Set a location or a reading"}{info ? ` · mag ${info.nelm}` : ""}</Text>
        </View>
      </View>
      <Text style={{ color: colors.ink, fontFamily: font.sb, marginTop: 10 }}>
        {source === "sqm" ? `Measured · SQM ${user.sqm} → Bortle ${user.bortle}` : source === "manual" ? `Set by you · Bortle ${user.bortle}` : `Estimated from location · Bortle ${user.estimated_bortle ?? user.bortle ?? "–"}`}
      </Text>
      {source !== "estimated" && user.estimated_bortle != null ? <Text style={{ color: colors.ink3 }}>Location estimate is Bortle {user.estimated_bortle}</Text> : null}
      {user.latitude != null ? <Text style={{ color: colors.ink3, marginTop: 2 }}>Only you see these coordinates.</Text> : null}
      <Text style={{ color: colors.ink2, marginTop: 12, fontFamily: font.sb }}>Manual override</Text>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 6, opacity: source === "sqm" ? 0.4 : 1 }}>
        {[1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => (
          <Pressable key={n} disabled={source === "sqm"} testID={`${testID}-pick-${n}`}
            onPress={() => patch({ bortle: n, bortle_source: "manual" })}
            style={{ width: 32, height: 32, borderRadius: 10, alignItems: "center", justifyContent: "center", borderWidth: user.bortle === n ? 2 : 1, borderColor: user.bortle === n ? colors.pri : colors.line, backgroundColor: colors.surf2 }}>
            <Text style={{ color: colors.ink, fontFamily: font.b }}>{n}</Text>
          </Pressable>
        ))}
      </View>
      {source === "manual" ? <Pressable onPress={() => patch({ bortle_source: "estimated" })} testID={`${testID}-reset`}><Text style={{ color: colors.acc, marginTop: 6 }}>Reset to estimate</Text></Pressable> : null}
      {source === "sqm" ? <Text style={{ color: colors.ink3, marginTop: 4 }}>Locked while an SQM reading is saved.</Text> : null}
      <Text style={{ color: colors.ink2, marginTop: 12, fontFamily: font.sb }}>SQM reading</Text>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 6 }}>
        <TextInput testID={`${testID}-sqm`} value={sqmText} onChangeText={setSqmText} keyboardType="decimal-pad" placeholder="e.g. 21.30"
          placeholderTextColor={colors.ink3} style={{ color: colors.ink, borderWidth: 1, borderColor: colors.line, borderRadius: 12, padding: 8, minWidth: 100 }} />
        <Text style={{ color: colors.ink3 }}>mag/arcsec²</Text>
        <Pressable testID={`${testID}-save-sqm`} onPress={() => {
          const n = Number(sqmText);
          if (bortleFromSqm(n) == null) { setMsg("Check the reading"); return; }
          void patch({ sqm: n });
        }}><Text style={{ color: colors.acc, fontFamily: font.b }}>Save</Text></Pressable>
        {user.sqm != null ? <Pressable testID={`${testID}-clear-sqm`} onPress={() => { setSqmText(""); void patch({ sqm: null }); }}><Text style={{ color: colors.ink2 }}>Clear</Text></Pressable> : null}
      </View>
      <Text style={{ color: colors.ink3, marginTop: 6 }}>A reading takes precedence over a manual pick and the estimate.</Text>
      {msg ? <Text style={{ color: colors.err, marginTop: 6 }}>{msg}</Text> : null}
    </View>
  );
}
