import { useEffect, useState } from "react";
import { Platform, Pressable, Text, View } from "react-native";
import { activateKeepAwakeAsync, deactivateKeepAwake } from "expo-keep-awake";
import { useAsiair } from "./asiair/rn/controller";
import { isDesktopHostShell } from "./hosting";
import { colors, font } from "./theme";
import { KEEP_AWAKE_PREF, queuedSubCount, shouldKeepAwake, uploadPauseBanner } from "./uploadPause";

const AWAKE_TAG = "star-party-upload";

let keepAwakeEnabled = true;
const listeners = new Set<(on: boolean) => void>();

export function keepAwakePreference(): boolean {
  return keepAwakeEnabled;
}

export function setKeepAwakePreference(on: boolean): void {
  keepAwakeEnabled = on;
  for (const listener of listeners) listener(on);
  try {
    const store = globalThis.localStorage;
    store?.setItem(KEEP_AWAKE_PREF, on ? "1" : "0");
  } catch { /* native has no localStorage */ }
}

function readPreference(): boolean {
  try {
    const stored = globalThis.localStorage?.getItem(KEEP_AWAKE_PREF);
    if (stored === "0") return false;
    if (stored === "1") return true;
  } catch { /* native */ }
  return keepAwakeEnabled;
}

export function useUploadActivity() {
  const state = useAsiair();
  const watching = state.watch?.status === "watching";
  const uploading = !!state.job && state.job.phase !== "done" && !(state.progress?.done);
  const queued = queuedSubCount({
    pending: state.progress?.pending,
    queued: state.queue?.queued,
    uploading: state.queue?.uploading,
  });
  return { watching, uploading, queued, job: state.job, watch: state.watch };
}

export function UploadKeepAwake() {
  const { watching, uploading } = useUploadActivity();
  const [enabled, setEnabled] = useState(readPreference);
  useEffect(() => {
    listeners.add(setEnabled);
    return () => { listeners.delete(setEnabled); };
  }, []);
  useEffect(() => {
    if (Platform.OS === "web" || isDesktopHostShell()) return undefined;
    if (!shouldKeepAwake({ watching, uploading, enabled })) return undefined;
    try { activateKeepAwakeAsync(AWAKE_TAG).catch(() => {}); } catch { /* unavailable */ }
    return () => { try { deactivateKeepAwake(AWAKE_TAG).catch?.(() => {}); } catch { /* unavailable */ } };
  }, [watching, uploading, enabled]);
  return null;
}

export function UploadPauseBanner({ force = false }: { force?: boolean }) {
  const { watching, uploading, queued } = useUploadActivity();
  const [enabled, setEnabled] = useState(readPreference);
  useEffect(() => {
    listeners.add(setEnabled);
    return () => { listeners.delete(setEnabled); };
  }, []);
  const desktop = isDesktopHostShell() && Platform.OS === "web";
  const banner = uploadPauseBanner({ watching, uploading: uploading || force, queued, desktop });
  if (!banner.visible) return null;
  return (
    <View testID="upload-pause-banner" style={{ backgroundColor: colors.surf, borderBottomWidth: 1, borderBottomColor: colors.warn, paddingHorizontal: 14, paddingVertical: 10, gap: 6 }}>
      <Text style={{ color: colors.ink, fontFamily: font.sb, fontSize: 13, lineHeight: 18 }}>{banner.text}</Text>
      <Text testID="upload-pause-queued" style={{ color: colors.warn, fontFamily: font.m, fontSize: 12 }}>{banner.queuedLine}</Text>
      <Pressable
        testID="keep-awake-toggle"
        accessibilityRole="switch"
        accessibilityState={{ checked: enabled }}
        onPress={() => setKeepAwakePreference(!enabled)}
        style={{ alignSelf: "flex-start", minHeight: 44, justifyContent: "center" }}
      >
        <Text style={{ color: colors.acc, fontFamily: font.sb, fontSize: 13 }}>{enabled ? "Screen stays on" : "Allow screen to sleep"}</Text>
      </Pressable>
    </View>
  );
}
