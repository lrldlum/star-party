// Sub list: lights on the ASIAIR grouped by target and night.
import { useRouter } from "expo-router";
import { useState } from "react";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { asiair, useAsiair } from "../../src/asiair/rn/controller";
import { colors, font } from "../../src/theme";
import { styles } from "../../src/asiair/rn/styles";
import { withV5 } from "../../src/v5/withV5";

const mb = (n: number) => (n / 1048576).toFixed(n > 1e9 ? 0 : 1);

function AsiairSubs() {
  const router = useRouter();
  const s = useAsiair();
  const [picked, setPicked] = useState<string[]>([]);
  const toggle = (k: string) => setPicked((p) => (p.includes(k) ? p.filter((x) => x !== k) : [...p, k]));

  async function download(keys: string[]) {
    router.push("/asiair/transfer");
    await asiair.download(keys);
  }
  async function goLive(share: string, target: string) {
    await asiair.startLive(share, target, 10);
    router.push("/asiair/transfer");
  }

  return (
    <ScrollView style={styles.screen} contentContainerStyle={{ paddingBottom: 48 }}
      refreshControl={<RefreshControl refreshing={s.listing} onRefresh={() => asiair.list()} tintColor={colors.teal} />}>
      <Text style={styles.kicker}>{s.host ? `ASIAIR · ${s.host}` : "ASIAIR"}</Text>
      <Text style={styles.title}>Subs on your ASIAIR</Text>
      <Text style={styles.muted}>Light frames from Autorun and Plan. Darks, flats, bias, previews and stacked masters are left alone. Pull down to refresh.</Text>
      <Pressable style={styles.ghost} onPress={() => asiair.list(true)}><Text style={styles.ghostText}>Read exposure, gain, filter and temperature from headers</Text></Pressable>
      {s.groups.length === 0 && !s.listing ? <Text style={[styles.muted, { marginTop: 16 }]}>No light subs yet. Start a sequence on the ASIAIR, then pull down.</Text> : null}
      {s.groups.map((g) => {
        const on = picked.includes(g.key);
        const first = g.subs[g.subs.length - 1];
        const meta = [first?.meta.exptime ? `${first.meta.exptime}s` : null, first?.meta.gain != null ? `gain ${first.meta.gain}` : null,
          g.filters.length ? g.filters.join("/") : null, first?.meta.ccdTemp != null ? `${first.meta.ccdTemp}°C` : null].filter(Boolean).join(" · ");
        return (
          <Pressable key={g.key} onPress={() => toggle(g.key)} style={[styles.card, on && { borderColor: colors.amber }]}>
            <View style={{ flexDirection: "row", justifyContent: "space-between" }}>
              <Text style={styles.stepTitle}>{g.target}</Text>
              <Text style={{ fontFamily: font.r, color: on ? colors.amber : colors.muted }}>{on ? "Selected" : "Tap to select"}</Text>
            </View>
            <Text style={styles.mutedSmall}>Night of {g.night} · {g.count} subs · {mb(g.bytes)} MB · {(g.exposureSec / 60).toFixed(0)} min</Text>
            <Text style={styles.mutedSmall}>Newest {new Date(g.newest).toLocaleTimeString()}{meta ? ` · ${meta}` : ""} · {g.shares.join(", ")}</Text>
            <View style={{ flexDirection: "row", gap: 16, marginTop: 8 }}>
              <Pressable onPress={() => download([g.key])}><Text style={{ fontFamily: font.r, color: colors.teal }}>Copy these</Text></Pressable>
              <Pressable onPress={() => goLive(g.shares[0], g.target)}><Text style={{ fontFamily: font.r, color: colors.teal }}>Live: copy new subs as they land</Text></Pressable>
            </View>
          </Pressable>
        );
      })}
      {picked.length ? (
        <Pressable style={styles.button} onPress={() => download(picked)}><Text style={styles.buttonText}>Copy {picked.length} selected</Text></Pressable>
      ) : null}
      {s.error ? <Text style={styles.error}>{s.error}</Text> : null}
    </ScrollView>
  );
}

export default withV5(AsiairSubs, { art: "app" });
