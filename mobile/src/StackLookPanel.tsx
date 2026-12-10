// Host sliders for the live stack display. Participants see a read-only chip.
// Slider moves update the labels at once and debounce the preview render.
import { useEffect, useMemo, useRef, useState } from "react";
import { Image, Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { api, getServer, getToken } from "./api";
import {
  DEC6_LOOK, LOOK_SLIDERS, cloneLook, chipText, createDebounce, sliderValue, withSlider,
  type DisplayLook, type SliderSpec,
} from "./stackLook";
import { colors, font, glassCard } from "./theme";

type Props = {
  stackId: string | null;
  canEdit: boolean;
  initial?: DisplayLook | null;
  previewUrl?: string | null;
  server?: string;
};

export function StackLookPanel({ stackId, canEdit, initial, previewUrl, server = "" }: Props) {
  const [look, setLook] = useState<DisplayLook>(initial ? cloneLook(initial) : cloneLook());
  const [busy, setBusy] = useState("");
  const [image, setImage] = useState<string | null>(previewUrl ? server + previewUrl : null);
  const debounce = useMemo(() => createDebounce(400), []);
  const generation = useRef(0);

  useEffect(() => {
    if (initial) setLook(cloneLook(initial));
  }, [initial]);
  useEffect(() => () => debounce.cancel(), [debounce]);

  async function push(next: LookPush, immediate = false) {
    if (!stackId || !canEdit) return;
    const run = () => {
      const ticket = ++generation.current;
      setBusy("Rendering preview…");
      const body = JSON.stringify(next);
      if (Platform.OS === "web") {
        Promise.all([getServer(), getToken()]).then(async ([origin, token]) => {
          const res = await fetch(`${origin}/api/stacks/${stackId}/display-look/preview`, {
            method: "POST",
            headers: { Authorization: token ? `Bearer ${token}` : "", "Content-Type": "application/json" },
            body,
          });
          if (ticket !== generation.current || !res.ok) return;
          const blob = await res.blob();
          setImage(URL.createObjectURL(blob));
        }).catch(() => undefined);
      }
      api(`/api/stacks/${stackId}/display-look`, { method: "PUT", body })
        .then((saved) => {
          if (ticket !== generation.current) return;
          if (saved?.display_look) setLook(saved.display_look);
          if (saved?.preview_url) setImage(server + saved.preview_url);
          setBusy("");
        })
        .catch(() => setBusy(""));
    };
    if (immediate) debounce.flush(run);
    else debounce.push(run);
  }

  function change(spec: SliderSpec, value: number) {
    const next = withSlider(look, spec, value);
    setLook(next);
    void push(next);
  }

  async function reset() {
    if (!stackId || !canEdit) return;
    debounce.cancel();
    setLook(cloneLook());
    setBusy("Resetting…");
    try {
      const saved = await api(`/api/stacks/${stackId}/display-look/reset`, { method: "POST" });
      if (saved?.display_look) setLook(saved.display_look);
      if (saved?.preview_url) setImage(server + saved.preview_url);
    } finally {
      setBusy("");
    }
  }

  const chip = chipText(look);
  return (
    <View style={styles.wrap} testID="stack-look">
      <View style={styles.head}>
        <Text style={styles.kicker}>STACK LOOK</Text>
        {canEdit ? <Text style={styles.hostTag}>HOST ONLY</Text> : null}
      </View>
      {image ? <Image source={{ uri: image }} style={styles.preview} resizeMode="cover" accessibilityLabel="Live stack preview" /> : null}
      {canEdit ? (
        <View style={{ gap: 10 }} testID="stack-look-sliders">
          {LOOK_SLIDERS.map((spec) => (
            <LookSlider key={`${spec.group}.${spec.key}`} spec={spec} value={sliderValue(look, spec)} onChange={(value) => change(spec, value)} />
          ))}
          <View style={styles.actions}>
            <Pressable onPress={() => void reset()} style={styles.reset} testID="stack-look-reset" accessibilityRole="button">
              <Text style={styles.resetText}>Reset to Dec 6</Text>
            </Pressable>
            <Pressable onPress={() => void push(look, true)} style={styles.apply} testID="stack-look-apply" accessibilityRole="button">
              <Text style={styles.applyText}>Apply to party</Text>
            </Pressable>
          </View>
          <Text style={styles.hint}>{busy || "Changes update your preview, then everyone's live view."}</Text>
        </View>
      ) : (
        <View testID="stack-look-chip">
          <Text style={styles.chip}>{chip}</Text>
          <Text style={styles.hint}>A read-only chip. Members can still pinch to zoom, but cannot change the look.</Text>
        </View>
      )}
    </View>
  );
}

function LookSlider({ spec, value, onChange }: { spec: SliderSpec; value: number; onChange: (value: number) => void }) {
  const [width, setWidth] = useState(1);
  const frac = Math.min(1, Math.max(0, (value - spec.min) / (spec.max - spec.min || 1)));
  function fromX(x: number) {
    const raw = spec.min + Math.min(1, Math.max(0, x / Math.max(width, 1))) * (spec.max - spec.min);
    const stepped = Math.round(raw / spec.step) * spec.step;
    onChange(Math.min(spec.max, Math.max(spec.min, stepped)));
  }
  return (
    <View>
      <View style={styles.sliderLabel}>
        <Text style={styles.label}>{spec.label}</Text>
        <Text style={styles.value}>{spec.format(value)}</Text>
      </View>
      <View
        style={styles.track}
        onLayout={(event) => setWidth(event.nativeEvent.layout.width)}
        onStartShouldSetResponder={() => true}
        onMoveShouldSetResponder={() => true}
        onResponderGrant={(event) => fromX(event.nativeEvent.locationX)}
        onResponderMove={(event) => fromX(event.nativeEvent.locationX)}
        accessibilityRole="adjustable"
        accessibilityLabel={spec.label}
      >
        <View style={[styles.fill, { width: `${frac * 100}%` }]} />
        <View style={[styles.knob, { left: `${frac * 100}%` }]} />
      </View>
    </View>
  );
}

type LookPush = DisplayLook;

const styles = StyleSheet.create({
  wrap: { ...glassCard, padding: 14, gap: 12, marginTop: 12 },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  kicker: { color: colors.ink3, fontFamily: font.b, fontSize: 11, letterSpacing: 1.2 },
  hostTag: { color: colors.pri, fontFamily: font.b, fontSize: 10, letterSpacing: 0.8 },
  preview: { width: "100%", height: 160, borderRadius: 12, backgroundColor: colors.surf },
  sliderLabel: { flexDirection: "row", justifyContent: "space-between", marginBottom: 6 },
  label: { color: colors.ink, fontFamily: font.sb, fontSize: 13 },
  value: { color: colors.pri, fontFamily: font.sb, fontSize: 13 },
  track: { height: 22, justifyContent: "center" },
  fill: { position: "absolute", left: 0, height: 4, borderRadius: 2, backgroundColor: colors.pri },
  knob: { position: "absolute", width: 16, height: 16, borderRadius: 8, backgroundColor: "#fff", marginLeft: -8 },
  actions: { flexDirection: "row", gap: 8, marginTop: 4 },
  reset: { flex: 1, height: 40, borderRadius: 20, borderWidth: 1, borderColor: colors.line, alignItems: "center", justifyContent: "center" },
  resetText: { color: colors.ink, fontFamily: font.sb, fontSize: 13 },
  apply: { flex: 1, height: 40, borderRadius: 20, backgroundColor: colors.pri, alignItems: "center", justifyContent: "center" },
  applyText: { color: colors.priInk, fontFamily: font.b, fontSize: 13 },
  hint: { color: colors.ink3, fontFamily: font.r, fontSize: 12, lineHeight: 16 },
  chip: { alignSelf: "flex-start", color: colors.ink, backgroundColor: colors.surf3, borderRadius: 14, overflow: "hidden", paddingHorizontal: 12, paddingVertical: 6, fontFamily: font.sb, fontSize: 12 },
});
