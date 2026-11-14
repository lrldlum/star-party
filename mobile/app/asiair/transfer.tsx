// Download and upload progress, plus live mode status.
import { Pressable, ScrollView, Text, View } from "react-native";
import { asiair, useAsiair } from "../../src/asiair/rn/controller";
import { colors } from "../../src/theme";
import { styles } from "../../src/asiair/rn/styles";

const LABEL: Record<string, string> = {
  downloaded: "Copied", resumed: "Copied (resumed)", already: "Already on phone", growing: "Still being written, will retry",
  error: "Failed, will retry", aborted: "Stopped",
};

export default function AsiairTransfer() {
  const s = useAsiair();
  const t = s.transfer;
  const pct = t.total ? Math.round((100 * t.bytes) / t.total) : 0;
  return (
    <ScrollView style={styles.screen} contentContainerStyle={{ paddingBottom: 48 }}>
      <Text style={styles.kicker}>ASIAIR → PHONE → PARTY</Text>
      <Text style={styles.title}>Transfers</Text>

      <View style={styles.card}>
        <Text style={styles.stepTitle}>{t.active ? `Copying ${t.fileIndex + 1} of ${t.fileCount}` : "Copy from ASIAIR"}</Text>
        <Text style={styles.mutedSmall}>{t.current ?? "Idle"}</Text>
        <View style={{ height: 8, backgroundColor: "#16283a", borderRadius: 4, marginTop: 8, overflow: "hidden" }}>
          <View style={{ width: `${t.active ? pct : 0}%`, height: 8, backgroundColor: colors.teal }} />
        </View>
        <Text style={styles.mutedSmall}>{t.active ? `${(t.bytes / 1048576).toFixed(1)} of ${(t.total / 1048576).toFixed(1)} MB` : ""}</Text>
        {t.active ? <Pressable style={styles.ghost} onPress={() => asiair.cancel()}><Text style={styles.ghostText}>Stop (keeps what is copied)</Text></Pressable> : null}
      </View>

      <View style={styles.card}>
        <Text style={styles.stepTitle}>Live mode {s.live.on ? "on" : "off"}</Text>
        <Text style={styles.mutedSmall}>
          {s.live.on ? `Checking ${s.live.target} every ${s.live.intervalSec} s · ${s.live.ticks} checks${s.live.lastTickAt ? ` · last ${new Date(s.live.lastTickAt).toLocaleTimeString()}` : ""}` : "Start it from a target on the sub list."}
        </Text>
        {s.live.lastError ? <Text style={styles.error}>Lost the ASIAIR for a moment: {s.live.lastError}. Retrying.</Text> : null}
        {s.live.on ? <Pressable style={styles.ghost} onPress={() => asiair.stopLive()}><Text style={styles.ghostText}>Stop live mode</Text></Pressable> : null}
      </View>

      <View style={styles.card}>
        <Text style={styles.stepTitle}>Upload to {s.stackName ?? "the party"}</Text>
        <Text style={styles.mutedSmall}>
          {s.queue.done} sent · {s.queue.queued + s.queue.uploading} waiting · {s.queue.failed} failed
        </Text>
        {s.queue.queued > 0 ? <Text style={styles.mutedSmall}>Subs wait safely on this phone while it has no internet (normal on the ASIAIR hotspot) and go out on their own when it does.</Text> : null}
        {!s.stackId ? <Text style={styles.error}>Open Connect ASIAIR from a party so copied subs know which stack to join.</Text> : null}
        <Pressable style={styles.ghost} onPress={() => asiair.retryUploads()}><Text style={styles.ghostText}>Retry uploads now</Text></Pressable>
        {s.queue.recent.slice(0, 12).map((i) => (
          <Text key={i.id} style={i.state === "failed" ? styles.error : styles.mutedSmall}>
            {i.state === "done" ? "✓" : i.state === "failed" ? "✕" : "…"} {i.filename}{i.subStatus ? ` · ${i.subStatus}` : ""}{i.error && i.state !== "done" ? ` · ${i.error}` : ""}
          </Text>
        ))}
      </View>

      {t.results.length ? (
        <View style={styles.card}>
          <Text style={styles.stepTitle}>Recent subs</Text>
          {t.results.slice(0, 30).map((r, i) => (
            <Text key={`${r.name}-${i}`} style={r.outcome === "error" ? styles.error : styles.mutedSmall}>{LABEL[r.outcome] ?? r.outcome} · {r.name}</Text>
          ))}
        </View>
      ) : null}
    </ScrollView>
  );
}
