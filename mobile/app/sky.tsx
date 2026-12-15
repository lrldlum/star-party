// Sky view: a small star map centered on the party's target with every member's field of view, color-coded,
// rotated and sized from their plate solve (or, before a solve, from mount pointing + their rig's scale).
// Live: polls GET /api/parties/{id}/sky every 5 s. Tap a frame for the member's rig.
// Stars: Yale Bright Star Catalogue (V/50 via CDS/VizieR), credited on screen. Renderer is our own code.
import { useLocalSearchParams } from "expo-router";
import { isDesktopHostShell } from "../src/hosting";
import { StarboardSky } from "../src/StarboardSky";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Dimensions, type GestureResponderEvent, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { api } from "../src/api";
import { coverageText, edges, fitView, fovLabel, frameAt, frameKey, frameTag, frameTitle, memberColors, solvedText, type SkyData, type SkyFrame, sourceText, starRadius, toScreen } from "../src/sky";
import { colors, font } from "../src/theme";
import { withV5 } from "../src/v5/withV5";

const W = Dimensions.get("window").width - 32;
const H = Math.round(W * 0.92);

function SkyScreen() {
  const { party } = useLocalSearchParams<{ party: string }>();
  if (isDesktopHostShell()) return <StarboardSky partyId={party ? String(party) : ""} />;
  return <PhoneSky party={party} />;
}

function PhoneSky({ party }: { party?: string }) {
  const [data, setData] = useState<SkyData | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setData(await api(`/api/parties/${encodeURIComponent(String(party))}/sky`));
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the sky view.");
    }
  }, [party]);
  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [load]);

  const view = useMemo(() => (data ? fitView(data, W, H) : null), [data]);
  const all = data ? [...data.frames, ...data.pending] : [];
  const color = memberColors(all.map(frameKey));
  const chosen = all.find((f) => frameKey(f) === sel) ?? null;

  function tap(e: GestureResponderEvent) {
    if (!view || !data) return;
    const f = frameAt(view, [...data.frames, ...data.pending.filter((p) => p.corners)], [e.nativeEvent.locationX, e.nativeEvent.locationY]);
    setSel(f ? frameKey(f) : null);
  }

  function Frame({ f }: { f: SkyFrame }) {
    if (!view || !f.corners) return null;
    const pts = f.corners.map((c) => toScreen(view, c[0], c[1]));
    const dashed = f.source !== "solved";
    const on = sel === frameKey(f);
    const top = pts.reduce((a, p) => (p[1] < a[1] ? p : a), pts[0]);
    return (
      <>
        {edges(pts).map((e, i) => (
          <View key={i} pointerEvents="none" style={{ position: "absolute", left: e.x, top: e.y - (on ? 1.5 : 1), width: e.len, height: 0,
            borderTopWidth: on ? 3 : 2, borderStyle: dashed ? "dashed" : "solid", borderColor: color[frameKey(f)], opacity: f.source === "pending" ? 0.6 : 1,
            transform: [{ rotate: `${e.angle}deg` }] }} />
        ))}
        <Text pointerEvents="none" style={[s.tag, { left: Math.min(W - 120, Math.max(0, top[0] - 40)), top: Math.max(0, top[1] - 22), color: color[frameKey(f)] }]}>
          {frameTag(f)}
        </Text>
      </>
    );
  }

  return (
    <ScrollView style={s.screen} contentContainerStyle={{ paddingBottom: 40 }}>
      <Text style={s.title}>Sky view{data ? ` · ${data.target}` : ""}</Text>
      <Text style={s.muted}>{data ? `${solvedText(data)} · ${coverageText(data)}` : "Loading…"}</Text>
      <Pressable onPress={tap} style={s.map} accessibilityLabel="Sky map with each member's field of view. Tap a frame for rig details.">
        {view && data?.stars?.map((st, i) => {
          const [x, y] = toScreen(view, st.ra, st.dec);
          if (x < -5 || y < -5 || x > W + 5 || y > H + 5) return null;
          const r = starRadius(st.vmag);
          return (
            <View key={i} pointerEvents="none" style={{ position: "absolute", left: x - r, top: y - r, width: 2 * r, height: 2 * r, borderRadius: r, backgroundColor: "#e8eef7", opacity: 0.9 }}>
              {st.name && st.vmag < 5.5 ? <Text style={s.starName} numberOfLines={1}>{st.name}</Text> : null}
            </View>
          );
        })}
        {view && data ? (
          <>
            <View pointerEvents="none" style={[s.crossH, { top: view.cy, left: view.cx - 8 }]} />
            <View pointerEvents="none" style={[s.crossV, { left: view.cx, top: view.cy - 8 }]} />
            {data.pending.map((f) => <Frame key={frameKey(f)} f={f} />)}
            {data.frames.map((f) => <Frame key={frameKey(f)} f={f} />)}
            <Text pointerEvents="none" style={[s.compass, { right: 8, top: 6 }]}>N ↑   E ←</Text>
          </>
        ) : null}
        {!data?.center ? <Text style={[s.muted, { margin: 16 }]}>Waiting for the first sub with pointing (RA/Dec) or a plate solve.</Text> : null}
      </Pressable>
      {chosen ? (
        <View style={[s.card, { borderColor: color[frameKey(chosen)] }]}>
          <Text style={s.name}>{frameTitle(chosen)}</Text>
          <Text style={s.muted}>{sourceText(chosen)}</Text>
          {chosen.rig ? <Text style={s.body}>{[chosen.rig.camera, chosen.rig.telescope, chosen.rig.binning && chosen.rig.binning > 1 ? `bin ${chosen.rig.binning}` : null].filter(Boolean).join(" · ")}</Text> : <Text style={s.body}>No rig on file</Text>}
          <Text style={s.body}>{[fovLabel(chosen), chosen.scale_arcsec_px ?? chosen.rig?.image_scale_arcsec_px ? `${(chosen.scale_arcsec_px ?? chosen.rig!.image_scale_arcsec_px)!.toFixed(2)}″/px` : null, chosen.pa_deg != null && chosen.source !== "pending" ? `PA ${chosen.pa_deg.toFixed(1)}°` : null].filter(Boolean).join(" · ")}</Text>
        </View>
      ) : null}
      <Text style={s.h}>Members</Text>
      {all.map((f) => (
        <Pressable key={frameKey(f)} style={[s.row, sel === frameKey(f) && { borderColor: color[frameKey(f)] }]} onPress={() => setSel(frameKey(f))} accessibilityRole="button">
          <View style={[s.swatch, { backgroundColor: color[frameKey(f)] }]} />
          <View style={{ flex: 1 }}>
            <Text style={s.name}>{frameTitle(f)}</Text>
            <Text style={s.small}>{sourceText(f)}{fovLabel(f) ? ` · ${fovLabel(f)}` : ""}</Text>
          </View>
        </Pressable>
      ))}
      {data?.analysis?.pairs.length ? (
        <>
          <Text style={s.h}>Overlap</Text>
          {data.analysis.pairs.map((p) => (
            <Text key={`${p.a}-${p.b}`} style={s.body}>{(() => { const t = (k: string) => { const f = all.find((x) => frameKey(x) === k); return f ? frameTag({ ...f, source: "solved" }) : k; }; return `${t(p.a)} ↔ ${t(p.b)}`; })()}: {p.overlap_pct.toFixed(0)}% of the smaller frame</Text>
          ))}
        </>
      ) : null}
      {data?.catalog ? <Text style={s.credit}>{data.catalog}</Text> : null}
      {error ? <Text style={s.err}>{error}</Text> : null}
    </ScrollView>
  );
}

const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "transparent", padding: 16 },
  title: { color: colors.ink, fontSize: 26, fontFamily: font.b },
  muted: { fontFamily: font.r, color: colors.muted, marginTop: 4 },
  map: { width: W, height: H, backgroundColor: "#03060b", borderRadius: 14, overflow: "hidden", marginTop: 12, borderColor: colors.line, borderWidth: 1 },
  tag: { position: "absolute", fontSize: 12, fontFamily: font.b, backgroundColor: "rgba(3,6,11,.7)", paddingHorizontal: 4, borderRadius: 4, overflow: "hidden" },
  starName: { fontFamily: font.r, position: "absolute", left: 8, top: -4, width: 60, color: "#8aa0b8", fontSize: 10 },
  crossH: { position: "absolute", width: 16, height: 1, backgroundColor: "rgba(255,255,255,.35)" },
  crossV: { position: "absolute", width: 1, height: 16, backgroundColor: "rgba(255,255,255,.35)" },
  compass: { fontFamily: font.r, position: "absolute", color: colors.muted, fontSize: 11 },
  card: { backgroundColor: colors.glass2, borderWidth: 2, borderRadius: 16, padding: 14, marginTop: 12 },
  name: { color: colors.ink, fontFamily: font.b, fontSize: 16 },
  body: { fontFamily: font.r, color: colors.ink, marginTop: 4 },
  small: { fontFamily: font.r, color: colors.muted, fontSize: 12, marginTop: 2 },
  h: { color: colors.ink, fontSize: 18, fontFamily: font.b, marginTop: 18 },
  row: { flexDirection: "row", alignItems: "center", gap: 10, minHeight: 56, borderWidth: 1, borderColor: colors.line, borderRadius: 12, padding: 10, marginTop: 8 },
  swatch: { width: 14, height: 14, borderRadius: 3 },
  credit: { fontFamily: font.r, color: colors.muted, fontSize: 11, marginTop: 18 },
  err: { fontFamily: font.r, color: colors.rose, marginTop: 10 },
});

export default withV5(SkyScreen, { art: "app" });
