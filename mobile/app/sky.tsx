// Sky view: a DSS/HiPS deep-sky chart centered on the party's target with every member's field of view,
// color-coded, rotated and sized from their plate solve or from their rig (focal length + sensor).
// Live: polls GET /api/parties/{id}/sky every 5 s. Tap a frame for the member's rig.
// Stars: Yale Bright Star Catalogue (V/50 via CDS/VizieR). Survey: DSS2 via CDS HiPS2FITS.
// Offline or a failed survey fetch falls back to the dark starfield.
import { useLocalSearchParams } from "expo-router";
import { isDesktopHostShell } from "../src/hosting";
import { StarboardSky } from "../src/StarboardSky";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Image, type GestureResponderEvent, Pressable, ScrollView, StyleSheet, Text, View, useWindowDimensions } from "react-native";
import { api } from "../src/api";
import {
  coverageText, edges, fitView, fovFootprints, fovLabel, frameAt, frameFootprints, frameKey, frameTag, frameTitle,
  memberColors, overlapIntersection, overlapLabel, polygonSpans, solvedText, sourceText, starRadius, toScreen,
  type OverlayMode, type SkyData, type SkyFrame, viewSurveyFov,
} from "../src/sky";
import { fetchSurveyDataUrl } from "../src/skySurvey";
import { colors, font } from "../src/theme";
import { withV5 } from "../src/v5/withV5";
import { themedSheet } from "../src/themedStyles";

function usablePartyId(value: unknown): string {
  const text = String(value ?? "").trim();
  return /^\d+$/.test(text) ? text : "";
}

async function resolveSkyPartyId(explicit?: string): Promise<string> {
  const fromUrl = usablePartyId(explicit);
  if (fromUrl) return fromUrl;
  try {
    const cur = await api("/api/parties/current");
    const id = usablePartyId(cur?.party?.id ?? cur?.id);
    if (id) return id;
  } catch { /* fall through */ }
  try {
    const listed = await api("/api/parties");
    const parties = Array.isArray(listed?.parties) ? listed.parties : [];
    const live = parties.find((row: { id?: number; status?: string }) => row?.status === "live") || parties[0];
    return usablePartyId(live?.id);
  } catch {
    return "";
  }
}

function SkyScreen() {
  const { party } = useLocalSearchParams<{ party?: string }>();
  const [partyId, setPartyId] = useState(() => usablePartyId(party));
  const [resolving, setResolving] = useState(!usablePartyId(party));
  useEffect(() => {
    let stop = false;
    setResolving(true);
    void resolveSkyPartyId(party).then((id) => {
      if (!stop) {
        setPartyId(id);
        setResolving(false);
      }
    });
    return () => { stop = true; };
  }, [party]);
  if (isDesktopHostShell()) return <StarboardSky partyId={partyId} />;
  if (resolving) return <PhoneSky party="" pending />;
  return <PhoneSky party={partyId} />;
}

function PhoneSky({ party, pending = false }: { party?: string; pending?: boolean }) {
  const [data, setData] = useState<SkyData | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [mode, setMode] = useState<OverlayMode>({ fov: true, frames: true });
  const [surveyUri, setSurveyUri] = useState<string | null>(null);
  const partyId = usablePartyId(party);
  const win = useWindowDimensions();
  const [mapSize, setMapSize] = useState({ w: 0, h: 0 });
  const W = Math.max(240, mapSize.w || Math.round((win.width - 164) * 0.62));
  const H = Math.max(180, mapSize.h || Math.round(win.height - 118));

  const load = useCallback(async (alive: () => boolean = () => true) => {
    if (!partyId) {
      if (alive()) setError(pending ? "" : "Open a live Star Party to see the sky view.");
      return;
    }
    try {
      const next = await api(`/api/parties/${encodeURIComponent(partyId)}/sky`);
      if (!alive()) return;
      setData(next);
      setError("");
    } catch (e) {
      if (!alive()) return;
      setError(e instanceof Error ? e.message : "Could not load the sky view.");
    }
  }, [partyId, pending]);
  useEffect(() => {
    let live = true;
    const alive = () => live;
    void load(alive);
    if (!partyId) return () => { live = false; };
    const t = setInterval(() => { void load(alive); }, 5000);
    return () => { live = false; clearInterval(t); };
  }, [load, partyId]);

  const view = useMemo(() => (data ? fitView(data, W, H) : null), [data]);
  const fovFrames = data ? fovFootprints(data) : [];
  const shotFrames = data ? frameFootprints(data) : [];
  const shown = [
    ...(mode.fov ? fovFrames : []),
    ...(mode.frames ? shotFrames : []),
  ];
  const all = data ? [...fovFrames, ...shotFrames] : [];
  const color = memberColors([...new Set(all.map(frameKey))]);
  const chosen = shown.find((f) => `${frameKey(f)}:${f.source}` === sel) ?? shown.find((f) => frameKey(f) === sel) ?? null;
  const overlap = data?.center && shown.length >= 2
    ? (mode.fov && data.fov_analysis?.intersection?.corners?.length && !mode.frames
      ? data.fov_analysis.intersection
      : overlapIntersection(shown, data.center.ra, data.center.dec))
    : null;

  useEffect(() => {
    if (!data?.center || !view) {
      setSurveyUri(null);
      return undefined;
    }
    let stop = false;
    const fov = viewSurveyFov(view, W, H);
    void fetchSurveyDataUrl(data.center.ra, data.center.dec, fov, W, H, data.survey?.path).then((uri) => {
      if (!stop) setSurveyUri(uri);
    });
    return () => { stop = true; };
  }, [data?.center?.ra, data?.center?.dec, data?.survey?.path, view?.k]);

  function tap(e: GestureResponderEvent) {
    if (!view || !data) return;
    const f = frameAt(view, shown, [e.nativeEvent.locationX, e.nativeEvent.locationY]);
    setSel(f ? `${frameKey(f)}:${f.source}` : null);
  }

  function Frame({ f }: { f: SkyFrame }) {
    if (!view || !f.corners) return null;
    const pts = f.corners.map((c) => toScreen(view, c[0], c[1]));
    const dashed = f.source !== "solved";
    const on = sel === `${frameKey(f)}:${f.source}` || sel === frameKey(f);
    const top = pts.reduce((a, p) => (p[1] < a[1] ? p : a), pts[0]);
    const stroke = f.source === "fov" ? 2 : on ? 3 : 2;
    return (
      <>
        {edges(pts).map((e, i) => (
          <View key={i} pointerEvents="none" style={{ position: "absolute", left: e.x, top: e.y - stroke / 2, width: e.len, height: 0,
            borderTopWidth: stroke, borderStyle: dashed ? "dashed" : "solid", borderColor: color[frameKey(f)], opacity: f.source === "pending" ? 0.6 : f.source === "fov" ? 0.85 : 1,
            transform: [{ rotate: `${e.angle}deg` }] }} />
        ))}
        <Text pointerEvents="none" style={[s.tag, { left: Math.min(W - 120, Math.max(0, top[0] - 40)), top: Math.max(0, top[1] - 22), color: color[frameKey(f)] }]}>
          {f.source === "fov" ? `${frameTag({ ...f, source: "solved" })} · FOV` : frameTag(f)}
        </Text>
      </>
    );
  }

  const overlapPts = view && overlap?.corners?.length ? overlap.corners.map((c) => toScreen(view, c[0], c[1])) : [];

  return (
    <View style={[s.screen, { flexDirection: "row", gap: 12 }]}>
    <View style={{ flex: 1.6, minWidth: 0, minHeight: 0 }}>
      <Text style={s.title}>Sky view{data ? ` · ${data.target}` : ""}</Text>
      <Text style={s.muted}>{data ? `${solvedText(data)} · ${coverageText(data)}` : (pending || partyId ? "Loading…" : "No live Star Party is open.")}</Text>
      <View style={s.toggles}>
        <Pressable onPress={() => setMode((m) => ({ ...m, fov: !m.fov }))} style={[s.toggle, mode.fov && s.toggleOn]} accessibilityRole="button" accessibilityState={{ selected: mode.fov }} aria-pressed={mode.fov} testID="sky-toggle-fov">
          <Text style={[s.toggleText, mode.fov && s.toggleTextOn]}>FOV</Text>
        </Pressable>
        <Pressable onPress={() => setMode((m) => ({ ...m, frames: !m.frames }))} style={[s.toggle, mode.frames && s.toggleOn]} accessibilityRole="button" accessibilityState={{ selected: mode.frames }} aria-pressed={mode.frames} testID="sky-toggle-frames">
          <Text style={[s.toggleText, mode.frames && s.toggleTextOn]}>Frames</Text>
        </Pressable>
      </View>
      <Pressable onPress={tap} onLayout={(event) => { const { width, height } = event.nativeEvent.layout; if (width && height && (width !== mapSize.w || height !== mapSize.h)) setMapSize({ w: Math.round(width), h: Math.round(height) }); }} style={[s.map, { flex: 1, minHeight: 180 }]} accessibilityLabel="Sky map with each member's field of view. Tap a frame for rig details.">
        {surveyUri ? <Image source={{ uri: surveyUri }} style={s.survey} resizeMode="cover" accessibilityIgnoresInvertColors /> : null}
        {view && data?.stars?.map((st, i) => {
          const [x, y] = toScreen(view, st.ra, st.dec);
          if (!Number.isFinite(x) || !Number.isFinite(y) || x < -5 || y < -5 || x > W + 5 || y > H + 5) return null;
          const r = starRadius(st.vmag);
          if (!Number.isFinite(r) || r <= 0) return null;
          return (
            <View key={i} pointerEvents="none" style={{ position: "absolute", left: x - r, top: y - r, width: 2 * r, height: 2 * r, borderRadius: r, backgroundColor: "#e8eef7", opacity: surveyUri ? 0.35 : 0.9 }}>
              {st.name && st.vmag < 5.5 ? <Text style={s.starName} numberOfLines={1}>{st.name}</Text> : null}
            </View>
          );
        })}
        {overlapPts.length >= 3 ? polygonSpans(overlapPts, 2).map((span, i) => (
          <View key={`ov-${i}`} pointerEvents="none" style={{ position: "absolute", left: span.x0, top: span.y, width: Math.max(0, span.x1 - span.x0), height: 2, backgroundColor: "rgba(255,255,255,0.22)" }} />
        )) : null}
        {view && data ? (
          <>
            <View pointerEvents="none" style={[s.crossH, { top: view.cy, left: view.cx - 8 }]} />
            <View pointerEvents="none" style={[s.crossV, { left: view.cx, top: view.cy - 8 }]} />
            {mode.fov ? fovFrames.map((f) => <Frame key={`fov-${frameKey(f)}`} f={f} />) : null}
            {mode.frames ? shotFrames.map((f) => <Frame key={`fr-${frameKey(f)}`} f={f} />) : null}
            <Text pointerEvents="none" style={[s.compass, { right: 8, top: 6 }]}>N ↑   E ←</Text>
            {overlap?.sq_deg ? <Text pointerEvents="none" style={s.overlapTag}>Common overlap</Text> : null}
          </>
        ) : null}
        {!data?.center ? <Text style={[s.muted, { margin: 16 }]}>Waiting for the first sub with pointing (RA/Dec) or a plate solve.</Text> : null}
      </Pressable>
      {overlap ? <Text style={s.muted} testID="sky-overlap">{overlapLabel(overlap, new Set(shown.map(frameKey)).size)}</Text> : null}
    </View>
    <ScrollView style={{ flex: 1, minWidth: 0 }} contentContainerStyle={{ paddingBottom: 24 }}>
      {chosen ? (
        <View style={[s.card, { borderColor: color[frameKey(chosen)] }]}>
          <Text style={s.name}>{frameTitle(chosen)}</Text>
          <Text style={s.muted}>{sourceText(chosen)}</Text>
          {chosen.rig ? <Text style={s.body}>{[chosen.rig.camera, chosen.rig.telescope, chosen.rig.binning && chosen.rig.binning > 1 ? `bin ${chosen.rig.binning}` : null].filter(Boolean).join(" · ")}</Text> : <Text style={s.body}>No rig on file</Text>}
          <Text style={s.body}>{[fovLabel(chosen), chosen.scale_arcsec_px ?? chosen.rig?.image_scale_arcsec_px ? `${(chosen.scale_arcsec_px ?? chosen.rig!.image_scale_arcsec_px)!.toFixed(2)}″/px` : null, chosen.pa_deg != null && chosen.source !== "pending" ? `PA ${chosen.pa_deg.toFixed(1)}°` : null].filter(Boolean).join(" · ")}</Text>
        </View>
      ) : null}
      <Text style={s.h}>Members</Text>
      {(mode.fov ? fovFrames : shotFrames).map((f) => (
        <Pressable key={`${f.source}-${frameKey(f)}`} style={[s.row, (sel === `${frameKey(f)}:${f.source}` || sel === frameKey(f)) && { borderColor: color[frameKey(f)] }]} onPress={() => setSel(`${frameKey(f)}:${f.source}`)} accessibilityRole="button">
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
      {data?.survey?.credit ? <Text style={s.credit}>{data.survey.credit}</Text> : surveyUri ? <Text style={s.credit}>Deep-sky background: DSS2 color via CDS HiPS2FITS.</Text> : <Text style={s.credit}>Survey image unavailable. Showing the starfield.</Text>}
      {error ? <Text style={s.err}>{error}</Text> : null}
    </ScrollView>
    </View>
  );
}

const s = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: "transparent", padding: 12 },
  title: { color: colors.ink, fontSize: 28, lineHeight: 34, fontFamily: font.b, fontWeight: "700" },
  muted: { fontFamily: font.r, color: colors.muted, marginTop: 4 },
  toggles: { flexDirection: "row", gap: 8, marginTop: 12 },
  toggle: { height: 28, paddingHorizontal: 12, borderRadius: 14, backgroundColor: colors.surf3, justifyContent: "center" },
  toggleOn: { backgroundColor: "rgba(98,214,190,0.18)" },
  toggleText: { color: colors.muted, fontFamily: font.b, fontSize: 13 },
  toggleTextOn: { color: colors.ink },
  map: { backgroundColor: "#000000", borderRadius: 12, overflow: "hidden", marginTop: 8, flex: 1 },
  survey: { position: "absolute", left: 0, top: 0, width: "100%", height: "100%" },
  tag: { position: "absolute", fontSize: 12, fontFamily: font.b, backgroundColor: "rgba(3,6,11,.7)", paddingHorizontal: 4, borderRadius: 4, overflow: "hidden" },
  starName: { fontFamily: font.r, position: "absolute", left: 8, top: -4, width: 60, color: "#8aa0b8", fontSize: 10 },
  crossH: { position: "absolute", width: 16, height: 1, backgroundColor: "rgba(255,255,255,.35)" },
  crossV: { position: "absolute", width: 1, height: 16, backgroundColor: "rgba(255,255,255,.35)" },
  compass: { fontFamily: font.r, position: "absolute", color: colors.muted, fontSize: 11 },
  overlapTag: { position: "absolute", left: 8, bottom: 8, color: "#f4f7fb", fontFamily: font.b, fontSize: 11, backgroundColor: "rgba(3,6,11,.7)", paddingHorizontal: 6, paddingVertical: 2, borderRadius: 4, overflow: "hidden" },
  card: { backgroundColor: colors.surf, borderRadius: 12, padding: 14, marginTop: 12 },
  name: { color: colors.ink, fontFamily: font.b, fontSize: 16 },
  body: { fontFamily: font.r, color: colors.ink, marginTop: 4 },
  small: { fontFamily: font.r, color: colors.muted, fontSize: 12, marginTop: 2 },
  h: { color: colors.ink, fontSize: 18, fontFamily: font.b, marginTop: 18 },
  row: { flexDirection: "row", alignItems: "center", gap: 10, minHeight: 52, paddingVertical: 10, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.hair },
  swatch: { width: 14, height: 14, borderRadius: 3 },
  credit: { fontFamily: font.r, color: colors.muted, fontSize: 11, marginTop: 18 },
  err: { fontFamily: font.r, color: colors.rose, marginTop: 10 },
}));

export default withV5(SkyScreen, { art: "app" });
