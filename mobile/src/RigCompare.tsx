// Host's "…" menu on a join request: the requester's rig next to the host's, with the scale / field gap.
// Mixing wide and narrow rigs is always allowed, so there is no block here, only the disparity. Missing = "Not set".
import { useEffect, useState } from "react";
import { Text, View } from "react-native";
import { api } from "./api";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

export const NOT_SET = "Not set";

type Rig = Record<string, any> | null;
type Disparity = { allowed: boolean; label: string; level: "close" | "moderate" | "far" | null; bar: number | null;
  scale_ratio: number | null; fov_ratio: number | null; their_scale?: number; host_scale?: number; note: string | null };

const val = (v: unknown, unit = "") => (v === null || v === undefined || v === "" ? NOT_SET : `${v}${unit}`);
const fov = (r: Rig) => (r && r.fov_arcmin ? `${r.fov_arcmin[0]}′ × ${r.fov_arcmin[1]}′ (${r.fov_deg[0]}° × ${r.fov_deg[1]}°)` : NOT_SET);
const sensor = (r: Rig) => (r && r.sensor_w_mm && r.sensor_h_mm ? `${r.sensor_w_mm} × ${r.sensor_h_mm} mm (${r.sensor_px?.[0]} × ${r.sensor_px?.[1]} px)` : NOT_SET);

export function rigRows(a: Rig, b: Rig): [string, string, string][] {
  const both = (f: (r: Rig) => string): [string, string] => [a ? f(a) : NOT_SET, b ? f(b) : NOT_SET];
  return [
    ["Scope", ...both((r) => val(r!.telescope) + (r!.aperture_mm ? ` · ${r!.aperture_mm} mm` : ""))],
    ["Focal length", ...both((r) => (r!.focal_mm ? `${r!.focal_mm} mm · f/${r!.f_ratio}${r!.reducer ? ` (${r!.reducer})` : ""}` : NOT_SET))],
    ["Camera", ...both((r) => val(r!.camera) + (r!.color ? ` · ${r!.color === "mono" ? "mono" : "colour"}` : ""))],
    ["Sensor", ...both(sensor)],
    ["Pixel size", ...both((r) => val(r!.pixel_um, " µm") + (r!.binning && r!.binning > 1 ? ` · bin ${r!.binning}` : ""))],
    ["Mount", ...both((r) => val(r!.mount))],
    ["Filters", ...both((r) => val(r!.filters))],
    ["Image scale", ...both((r) => (r!.image_scale ? `${r!.image_scale}″/px` : NOT_SET))],
    ["Field of view", ...both(fov)],
  ];
}

const TONE = { close: colors.acc, moderate: colors.pri2, far: "#E0A94A" } as const; // amber, not red: a big gap is information, never an error

export function RigCompare({ partyId, userId, name }: { partyId: number; userId: number; name: string }) {
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api(`/api/parties/${partyId}/join-requests/${userId}/rig`).then(setData).catch((e) => setError(e instanceof Error ? e.message : "Could not load the rigs."));
  }, [partyId, userId]);
  if (error) return <Text style={styles.err}>{error}</Text>;
  if (!data) return <Text style={styles.muted}>Loading rigs…</Text>;
  const d: Disparity = data.disparity;
  const tone = d.level ? TONE[d.level] : colors.ink3;
  return (
    <View style={styles.panel} testID="rig-compare">
      <Text style={styles.head}>Rig comparison</Text>
      <View style={styles.row}>
        <Text style={[styles.k, styles.hd]}> </Text>
        <Text style={[styles.c, styles.hd]}>{name}</Text>
        <Text style={[styles.c, styles.hd]}>You (host)</Text>
      </View>
      {rigRows(data.theirs, data.host).map(([k, a, b]) => (
        <View key={k} style={styles.row}>
          <Text style={styles.k}>{k}</Text>
          <Text style={[styles.c, a === NOT_SET && styles.none]}>{a}</Text>
          <Text style={[styles.c, b === NOT_SET && styles.none]}>{b}</Text>
        </View>
      ))}
      <Text style={styles.head2}>Scale gap</Text>
      <View style={styles.track} testID="rig-disparity-bar"><View style={[styles.fill, { width: `${d.bar ?? 0}%`, backgroundColor: tone }]} /></View>
      <Text style={[styles.label, { color: tone }]} testID="rig-disparity-label">{d.label}</Text>
      {d.scale_ratio ? (
        <Text style={styles.nums} testID="rig-disparity-numbers">
          Image scale {d.their_scale}″/px vs {d.host_scale}″/px ({d.scale_ratio}×)
          {d.fov_ratio ? ` · field ${d.fov_ratio}× apart` : ""}
        </Text>
      ) : null}
      {d.note ? <Text style={styles.muted}>{d.note}</Text> : null}
      <Text style={styles.ok}>Wide and narrow rigs can mix. This never blocks a request.</Text>
    </View>
  );
}

const styles = themedSheet(() => ({
  panel: { marginTop: 10, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 10, gap: 4 },
  head: { color: colors.ink, fontFamily: font.b, fontSize: 14 },
  head2: { color: colors.ink3, fontFamily: font.b, fontSize: 11, letterSpacing: 0.6, marginTop: 10, textTransform: "uppercase" },
  row: { flexDirection: "row", gap: 8, paddingVertical: 2 },
  k: { color: colors.ink3, fontFamily: font.b, fontSize: 11, width: 82, textTransform: "uppercase", letterSpacing: 0.4 },
  c: { color: colors.ink, fontFamily: font.r, fontSize: 12, flex: 1 },
  hd: { fontFamily: font.b, color: colors.pri2 },
  none: { color: colors.ink3, fontStyle: "italic" },
  track: { height: 8, borderRadius: 4, backgroundColor: colors.track, overflow: "hidden" },
  fill: { height: 8, borderRadius: 4 },
  label: { fontFamily: font.b, fontSize: 15 },
  nums: { color: colors.ink, fontFamily: font.r, fontSize: 13 },
  muted: { color: colors.ink3, fontFamily: font.r, fontSize: 12 },
  ok: { color: colors.acc, fontFamily: font.b, fontSize: 12, marginTop: 4 },
  err: { color: colors.err, fontFamily: font.r, fontSize: 12 },
}));
