// Host-only "Build final masters" after a party is closed. Buttons only.
import { useEffect, useState } from "react";
import { Pressable, Text, View } from "react-native";
import { api } from "./api";
import { buildButtonLabel, canBuildFinalMasters, jobBusy, jobStatusLabel, type FinalJob } from "./finalMasters";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

type PartyLike = {
  id: number;
  status?: string;
  state?: string;
  is_host?: boolean;
};

export function FinalMastersPanel({ party }: { party: PartyLike }) {
  const [job, setJob] = useState<FinalJob | null>(null);
  const [error, setError] = useState("");
  const show = canBuildFinalMasters(party);

  useEffect(() => {
    if (!show) return;
    let stop = false;
    async function load() {
      try {
        const next = await api(`/api/parties/${party.id}/final-reprocess`);
        if (!stop) {
          setJob(next);
          if (next?.state === "completed" || next?.state === "running" || next?.state === "queued") setError("");
        }
      } catch (failure) {
        if (!stop) setError(failure instanceof Error ? failure.message : "Could not read final master status.");
      }
    }
    void load();
    const timer = setInterval(() => { void load(); }, jobBusy(job?.state) ? 1000 : 4000);
    return () => { stop = true; clearInterval(timer); };
  }, [party.id, show, job?.state]);

  async function build() {
    setError("");
    try {
      const next = await api(`/api/parties/${party.id}/final-reprocess`, { method: "POST" });
      setJob(next);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not start the final reprocess.");
      try { setJob(await api(`/api/parties/${party.id}/final-reprocess`)); } catch { /* keep the error */ }
    }
  }

  if (!show) return null;
  const busy = jobBusy(job?.state);
  return (
    <View style={styles.box} testID="final-masters-panel">
      <Text style={styles.label}>Final masters</Text>
      <Text style={styles.muted} testID="final-masters-status">{jobStatusLabel(job)}</Text>
      <Pressable style={styles.btn} onPress={() => void build()} disabled={busy} testID="build-final-masters" accessibilityRole="button">
        <Text style={styles.btnText}>{buildButtonLabel(job)}</Text>
      </Pressable>
      {error ? <Text style={styles.muted} testID="final-masters-error">{error}</Text> : null}
    </View>
  );
}

const styles = themedSheet(() => ({
  box: { borderWidth: 1, borderColor: colors.line, borderRadius: 12, padding: 12, gap: 8, marginTop: 12, backgroundColor: colors.surf },
  label: { fontFamily: font.b, fontSize: 16, color: colors.ink },
  muted: { fontFamily: font.r, fontSize: 13, lineHeight: 18, color: colors.ink3 },
  btn: { minHeight: 44, borderRadius: 8, borderWidth: 1, borderColor: colors.pri, alignItems: "center", justifyContent: "center", paddingHorizontal: 12 },
  btnText: { fontFamily: font.b, fontSize: 14, color: colors.pri },
}));
