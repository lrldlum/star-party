// Download and upload progress, plus live mode status.
import { useRouter } from "expo-router";
import { Pressable, ScrollView, Text, View } from "react-native";
import { asiair, useAsiair } from "../../src/asiair/rn/controller";
import { colors } from "../../src/theme";
import { styles } from "../../src/asiair/rn/styles";
import { withV5 } from "../../src/v5/withV5";

const LABEL: Record<string, string> = {
  downloaded: "Copied", resumed: "Copied (resumed)", already: "Already on phone", growing: "Still being written, will retry",
  error: "Failed, will retry", aborted: "Stopped",
};

function AsiairTransfer() {
  const s = useAsiair();
  const router = useRouter();
  const t = s.transfer;
  const p = s.progress;
  const pct = t.total ? Math.round((100 * t.bytes) / t.total) : 0;
  return (
    <ScrollView style={styles.screen} contentContainerStyle={{ paddingBottom: 48 }}>
      <Text style={styles.kicker}>ASIAIR → PHONE → PARTY</Text>
      <Text style={styles.title}>Transfers</Text>
      <Text style={styles.muted}>Uploads keep going while you use the rest of the app. Keep Star Party open: iPhone pauses it in the background, and it picks up where it stopped when you come back.</Text>

      {s.job && p ? (
        <View style={styles.card} testID="job-card">
          <Text style={styles.stepTitle}>{p.done ? "Upload finished" : s.job.phase === "paused" ? "Upload paused" : "Uploading to the party"} · {p.percent}%</Text>
          <Text style={styles.mutedSmall}>{p.label} · {p.copied} of {p.total} copied off the ASIAIR</Text>
          <View style={{ height: 8, backgroundColor: colors.track, borderRadius: 4, marginTop: 8, overflow: "hidden" }}>
            <View style={{ width: `${p.percent}%`, height: 8, backgroundColor: p.failed ? colors.rose : colors.teal }} />
          </View>
          {s.job.pausedReason ? <Text style={styles.error}>{s.job.pausedReason}</Text> : null}
          {s.job.copyFailed.slice(0, 5).map((f) => <Text key={f.key} style={styles.error}>✕ {f.key.split("/").pop()} · {f.detail}</Text>)}
          <Pressable style={styles.button} onPress={() => router.push({ pathname: "/party/[id]", params: { id: s.job!.partyId } })}>
            <Text style={styles.buttonText}>Open live view</Text>
          </Pressable>
          {p.failed || s.job.phase === "paused" ? <Pressable style={styles.ghost} onPress={() => asiair.retryJob()}><Text style={styles.ghostText}>Retry failed ({p.failed})</Text></Pressable> : null}
          {!p.done ? <Pressable style={styles.ghost} onPress={() => asiair.cancelJob()} testID="cancel-job"><Text style={styles.ghostText}>Cancel this upload</Text></Pressable> : null}
          {p.done ? <Pressable style={styles.ghost} onPress={() => asiair.dismissJob()}><Text style={styles.ghostText}>Dismiss</Text></Pressable> : null}
        </View>
      ) : null}

      <View style={styles.card}>
        <Text style={styles.stepTitle}>{t.active ? `Copying ${t.fileIndex + 1} of ${t.fileCount}` : "Copy from ASIAIR"}</Text>
        <Text style={styles.mutedSmall}>{t.current ?? "Idle"}</Text>
        <View style={{ height: 8, backgroundColor: colors.track, borderRadius: 4, marginTop: 8, overflow: "hidden" }}>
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

      <View style={styles.card} testID="preupload-gate">
        <Text style={styles.stepTitle}>Before upload</Text>
        <Pressable onPress={() => asiair.setPreuploadGate(!s.preupload.enabled)} testID="preupload-toggle">
          <Text style={styles.mutedSmall}>{s.preupload.enabled ? "On" : "Off"} · Skip cloudy, trailed, or blank lights before upload</Text>
        </Pressable>
        <Text style={styles.mutedSmall} testID="preupload-skipped">Skipped before upload: {s.queue.skipped}</Text>
        {s.preupload.lastReason ? <Text style={styles.error}>{s.preupload.lastReason}</Text> : null}
        {s.queue.skipped ? <Pressable style={styles.ghost} onPress={() => asiair.forceSkippedUploads()} testID="force-skipped"><Text style={styles.ghostText}>Force upload skipped lights</Text></Pressable> : null}
      </View>

      <View style={styles.card}>
        <Text style={styles.stepTitle}>Upload to {s.stackName ?? "the party"}</Text>
        <Text style={styles.mutedSmall}>
          {s.queue.done} sent · {s.queue.queued + s.queue.uploading} waiting · {s.queue.failed} failed · {s.queue.skipped} skipped
        </Text>
        {s.queue.queued > 0 ? <Text style={styles.mutedSmall}>Subs wait safely on this phone while it has no internet (normal on the ASIAIR hotspot) and go out on their own when it does.</Text> : null}
        {!s.stackId ? <Text style={styles.error}>Open Connect ASIAIR from a party so copied subs know which stack to join.</Text> : null}
        <Pressable style={styles.ghost} onPress={() => asiair.retryUploads()}><Text style={styles.ghostText}>Retry uploads now</Text></Pressable>
        {s.queue.recent.slice(0, 12).map((i) => (
          <Text key={i.id} style={i.state === "failed" ? styles.error : styles.mutedSmall}>
            {i.state === "done" ? "✓" : i.state === "failed" || i.state === "skipped" ? "✕" : "…"} {i.frameType ? `[${i.frameType}] ` : ""}{i.filename}{i.subStatus ? ` · ${i.subStatus}` : ""}{i.error && i.state !== "done" ? ` · ${i.error}` : ""}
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

export default withV5(AsiairTransfer, { art: "app" });
