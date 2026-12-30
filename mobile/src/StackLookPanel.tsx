// Phone room: the host edits the live look, everyone else sees the read-only chip.
// The room's own stage stays the live image. This panel does not paint a second picture.
import { useEffect, useMemo, useRef, useState } from "react";
import { Pressable, Text, View } from "react-native";
import { api } from "./api";
import {
  LOOK_SLIDERS, chipText, cloneLook, createDebounce, sliderValue, withSlider,
  type DisplayLook, type SliderSpec,
} from "./stackLook";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

type Props = {
  stackId: string | null;
  canEdit: boolean;
  initial?: DisplayLook | null;
};

export function StackLookPanel({ stackId, canEdit, initial }: Props) {
  const [look, setLook] = useState<DisplayLook>(initial ? cloneLook(initial) : cloneLook());
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState("");
  const debounce = useMemo(() => createDebounce(400), []);
  const generation = useRef(0);

  useEffect(() => {
    if (initial) setLook(cloneLook(initial));
  }, [initial]);
  useEffect(() => () => debounce.cancel(), [debounce]);

  function push(next: DisplayLook) {
    if (!stackId || !canEdit) return;
    const run = () => {
      const ticket = ++generation.current;
      setBusy("Rendering preview…");
      api(`/api/stacks/${stackId}/display-look`, { method: "PUT", body: JSON.stringify(next) })
        .then((saved) => {
          if (ticket !== generation.current) return;
          if (saved?.display_look) setLook(saved.display_look);
          setBusy("");
        })
        .catch(() => { if (ticket === generation.current) setBusy(""); });
    };
    debounce.push(run);
  }

  function change(spec: SliderSpec, value: number) {
    const next = withSlider(look, spec, value);
    setLook(next);
    push(next);
  }

  async function reset() {
    if (!stackId || !canEdit) return;
    debounce.cancel();
    setLook(cloneLook());
    setBusy("Resetting…");
    try {
      const saved = await api(`/api/stacks/${stackId}/display-look/reset`, { method: "POST" });
      if (saved?.display_look) setLook(saved.display_look);
    } finally {
      setBusy("");
    }
  }

  return (
    <View style={styles.wrap} testID="stack-look">
      <Text style={styles.chip} testID="stack-look-chip">{chipText(look)}</Text>
      {canEdit ? (
        <Pressable onPress={() => setOpen(!open)} testID="stack-look-toggle" accessibilityRole="button">
          <Text style={styles.toggle}>{open ? "Hide look" : "Look"}</Text>
        </Pressable>
      ) : null}
      {open && canEdit ? (
        <View testID="stack-look-sliders" style={{ gap: 10 }}>
          {LOOK_SLIDERS.map((spec) => (
            <LookSlider key={`${spec.group}.${spec.key}`} spec={spec} value={sliderValue(look, spec)} onChange={(value) => change(spec, value)} />
          ))}
          <Pressable onPress={() => void reset()} style={styles.reset} testID="stack-look-reset" accessibilityRole="button">
            <Text style={styles.toggle}>Reset</Text>
          </Pressable>
          {busy ? <Text style={styles.hint}>{busy}</Text> : null}
        </View>
      ) : null}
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

const styles = themedSheet(() => ({
  wrap: { gap: 8 },
  chip: { color: colors.ink, fontFamily: font.sb, fontSize: 12, lineHeight: 16 },
  toggle: { color: colors.acc, fontFamily: font.b, fontSize: 13 },
  hint: { color: colors.ink3, fontFamily: font.r, fontSize: 12 },
  sliderLabel: { flexDirection: "row", justifyContent: "space-between", marginBottom: 4 },
  label: { color: colors.ink, fontFamily: font.sb, fontSize: 13 },
  value: { color: colors.pri, fontFamily: font.sb, fontSize: 13 },
  track: { height: 22, justifyContent: "center" },
  fill: { position: "absolute", left: 0, height: 4, borderRadius: 2, backgroundColor: colors.pri },
  knob: { position: "absolute", width: 16, height: 16, borderRadius: 8, backgroundColor: "#fff", marginLeft: -8 },
  reset: { alignSelf: "flex-start", minHeight: 32, justifyContent: "center" },
}));
