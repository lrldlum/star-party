// Modular Night Emergence export control for recap, Library, and the live More panel.
import { useEffect, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import {
  fetchNightEmergenceStatus,
  startNightEmergence,
  waitForNightEmergence,
  type NightEmergenceStatus,
} from "./nightEmergence";
import { saveOrShareNightEmergence } from "./nightEmergenceShare";
import { colors, font, isDesktopStarboard } from "./theme";
import { themedSheet } from "./themedStyles";

type Props = {
  partyId?: string | number | null;
  stackId?: string | null;
  targetName?: string | null;
  compact?: boolean;
  night?: boolean;
};

function progressLabel(status: NightEmergenceStatus | null, busy: boolean) {
  if (busy && (!status || !status.ready)) {
    const pct = Math.max(1, Math.round(((status?.progress || 0) * 100)));
    return `Rendering… ${pct}%`;
  }
  if (status?.ready) return "Download / Share";
  return "Export Night Emergence";
}

function palette(night: boolean) {
  if (night) {
    return { ink: "#ff0000", muted: "#fa0000", panel: "#210000", line: "#780000", accent: "#ff0000", on: "#100000" };
  }
  if (isDesktopStarboard()) {
    return { ink: "#f2f6fc", muted: "#a8b7ca", panel: "#111d2b", line: "#304257", accent: "#21dce8", on: "#080f1c" };
  }
  return { ink: colors.ink, muted: colors.ink3, panel: colors.surf, line: colors.line, accent: colors.pri, on: colors.priInk };
}

export function NightEmergenceExport({ partyId, stackId, targetName, compact = false, night = false }: Props) {
  const tone = palette(night);
  const [status, setStatus] = useState<NightEmergenceStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const opts = { partyId, stackId };

  useEffect(() => {
    let stop = false;
    void fetchNightEmergenceStatus(opts).then((row) => {
      if (!stop) setStatus(row);
    }).catch(() => { /* idle until the first export */ });
    return () => { stop = true; };
  }, [partyId, stackId]);

  async function run() {
    setBusy(true);
    setError("");
    setNote("");
    try {
      if (status?.ready) {
        await saveOrShareNightEmergence(status, targetName, true);
        setNote("Night Emergence ready to save or share.");
        return;
      }
      const started = await startNightEmergence(opts);
      setStatus(started);
      const ready = started.ready ? started : await waitForNightEmergence(opts, setStatus);
      setStatus(ready);
      await saveOrShareNightEmergence(ready, targetName, true);
      setNote("Night Emergence ready to save or share.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not export Night Emergence.");
    } finally {
      setBusy(false);
    }
  }

  const label = progressLabel(status, busy);
  return (
    <View style={[styles.box, compact && styles.compact, { backgroundColor: compact ? "transparent" : tone.panel, borderColor: tone.line }]} testID="night-emergence">
      {compact ? null : <Text style={[styles.kicker, { color: tone.accent }]}>Night Emergence</Text>}
      {compact ? null : <Text style={[styles.muted, { color: tone.muted }]}>A ~15-second clip from the first sub to the group stack, with credits.</Text>}
      <Pressable style={[styles.btn, { backgroundColor: tone.accent, borderColor: tone.accent }]} onPress={() => void run()} disabled={busy} testID="night-emergence-export" accessibilityRole="button">
        <Text style={[styles.btnText, { color: tone.on }]}>{label}</Text>
      </Pressable>
      {note ? <Text style={[styles.muted, { color: tone.muted }]} testID="night-emergence-note">{note}</Text> : null}
      {error ? <Text style={[styles.muted, { color: tone.accent }]} testID="night-emergence-error">{error}</Text> : null}
    </View>
  );
}

const styles = themedSheet(() => ({
  box: { borderWidth: 1, borderRadius: 12, padding: 12, gap: 8, marginTop: 12 },
  compact: { borderWidth: 0, padding: 0, marginTop: 0 },
  kicker: { fontFamily: font.b, fontSize: 13, letterSpacing: 0.6 },
  muted: { fontFamily: font.r, fontSize: 13, lineHeight: 18 },
  btn: { minHeight: 44, borderRadius: 8, borderWidth: 1, alignItems: "center", justifyContent: "center", paddingHorizontal: 12 },
  btnText: { fontFamily: font.b, fontSize: 14 },
}));
