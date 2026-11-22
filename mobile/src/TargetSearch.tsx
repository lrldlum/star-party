// Pick any target: type a name (M45, NGC 7000, IC 434, Pleiades...) and tap a result, take the suggestion
// read from the ASIAIR, or enter RA / Dec by hand.
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { searchTargets, type TargetCard, type TargetPick } from "./parties";
import { colors } from "./theme";
import { parseRaDec } from "./coords";

export function TargetSearch({ onPick, suggestion, busy, cta = "Use this target" }: {
  onPick: (t: TargetPick, label: string) => void;
  suggestion?: TargetCard | null;
  busy?: boolean;
  cta?: string;
}) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<TargetCard[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [ra, setRa] = useState("");
  const [dec, setDec] = useState("");
  const [label, setLabel] = useState("");
  const seq = useRef(0);

  useEffect(() => {
    const mine = ++seq.current;
    if (!q.trim()) { setResults([]); setError(""); return; }
    setLoading(true);
    const t = setTimeout(async () => {
      try {
        const r = await searchTargets(q);
        if (mine === seq.current) { setResults(r); setError(r.length ? "" : "Nothing by that name. Try M31, NGC 7000, IC 434, or enter RA / Dec."); }
      } catch (e) {
        if (mine === seq.current) setError((e as Error).message);
      } finally {
        if (mine === seq.current) setLoading(false);
      }
    }, 250);
    return () => clearTimeout(t);
  }, [q]);

  function pickManual() {
    const p = parseRaDec(ra, dec);
    if ("error" in p) return setError(p.error);
    setError("");
    const name = (label.trim() || q.trim()) || undefined; // the object name next to the coordinates, if typed
    onPick({ name, ra: p.ra, dec: p.dec }, name || `RA ${p.ra.toFixed(3)} Dec ${p.dec.toFixed(3)}`);
  }

  return (
    <View>
      {suggestion ? (
        <Pressable style={[s.card, s.suggest]} onPress={() => onPick({ name: suggestion.name, ra: suggestion.ra, dec: suggestion.dec }, suggestion.name)}
          disabled={busy} testID="target-suggestion" accessibilityRole="button">
          <Text style={s.kicker}>FROM YOUR ASIAIR</Text>
          <Text style={s.title}>{suggestion.name}</Text>
          <Text style={s.muted}>{[suggestion.type, suggestion.aliases?.length ? `also ${suggestion.aliases.join(", ")}` : ""].filter(Boolean).join(" · ") || "Tap to use"}</Text>
        </Pressable>
      ) : null}
      <TextInput style={s.input} value={q} onChangeText={setQ} autoCorrect={false} autoCapitalize="characters"
        placeholder="Search: M45, NGC 7000, Horsehead…" placeholderTextColor={colors.muted} testID="target-search" />
      {loading ? <ActivityIndicator color={colors.amber} /> : null}
      {results.map((r) => (
        <Pressable key={`${r.name}${r.ra}`} style={s.card} disabled={busy} accessibilityRole="button" testID="target-result"
          onPress={() => onPick({ name: r.name, ra: r.ra, dec: r.dec }, r.name)}>
          <Text style={s.title}>{r.name}</Text>
          <Text style={s.muted}>{[r.type, r.aliases?.length ? r.aliases.join(", ") : "", `RA ${r.ra.toFixed(2)}° Dec ${r.dec.toFixed(2)}°`].filter(Boolean).join(" · ")}</Text>
        </Pressable>
      ))}
      {/* RA / Dec right under the object name: sexagesimal (05h35m17s, -05°23'28") or decimal degrees */}
      <Text style={s.muted}>or RA / Dec</Text>
      <View style={s.row}>
        <TextInput style={[s.input, { flex: 1 }]} value={ra} onChangeText={setRa} autoCorrect={false} autoCapitalize="none" keyboardType="numbers-and-punctuation"
          placeholder="RA 05h35m17s / 83.82" placeholderTextColor={colors.muted} testID="target-ra" accessibilityLabel="Right ascension" />
        <TextInput style={[s.input, { flex: 1 }]} value={dec} onChangeText={setDec} autoCorrect={false} autoCapitalize="none" keyboardType="numbers-and-punctuation"
          placeholder={"Dec -05°23'28\" / -5.39"} placeholderTextColor={colors.muted} testID="target-dec" accessibilityLabel="Declination" />
      </View>
      {ra.trim() || dec.trim() ? (
        <View>
          <TextInput style={s.input} value={label} onChangeText={setLabel} placeholder="Name for these coordinates (optional)" placeholderTextColor={colors.muted} testID="target-label" />
          <Pressable style={s.button} onPress={pickManual} disabled={busy} testID="target-manual-use"><Text style={s.buttonText}>{cta}</Text></Pressable>
        </View>
      ) : null}
      {error ? <Text style={s.error}>{error}</Text> : null}
    </View>
  );
}

const s = StyleSheet.create({
  input: { backgroundColor: "#0b141e", color: colors.ink, borderColor: colors.line, borderWidth: 1, borderRadius: 10, padding: 12, marginBottom: 8 },
  card: { backgroundColor: colors.card, borderRadius: 12, padding: 12, marginBottom: 8, borderWidth: 1, borderColor: colors.line },
  suggest: { borderColor: colors.amber },
  kicker: { color: colors.amber, letterSpacing: 1.2, fontSize: 11, fontWeight: "700" },
  title: { color: colors.ink, fontWeight: "700", fontSize: 16 },
  muted: { color: colors.muted },
  link: { color: colors.amber, marginVertical: 8 },
  row: { flexDirection: "row", gap: 8 },
  button: { backgroundColor: colors.amber, borderRadius: 999, padding: 12, alignItems: "center", marginTop: 4 },
  buttonText: { color: colors.amberInk, fontWeight: "800" },
  error: { color: "#ff8a80", marginTop: 6 },
});
