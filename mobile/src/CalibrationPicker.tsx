import { useEffect, useState } from "react";
import * as DocumentPicker from "expo-document-picker";
import { Platform, Pressable, Text, TextInput, View } from "react-native";
import { isDesktopHostShell } from "./hosting";
import { api, fetchCredentials, getServer, getToken } from "./api";
import { asiair, useAsiair } from "./asiair/rn/controller";
import { colors, isDesktopStarboard } from "./theme";
import { styles } from "./asiair/rn/styles";
import type { RemoteSub } from "./asiair/listing";
import type { CalibrationKind } from "./asiair/names";
import { multipartFields } from "./asiair/uploadQueue";

import { CALIBRATION_KINDS, key, type Selection, calibrationEndpoint } from "./calibrationSelection";
export { CALIBRATION_KINDS, type Selection, calibrationEndpoint, manualKindsForRig } from "./calibrationSelection";
const labels = { flat: "Flats", dark: "Darks", bias: "Bias", darkflat: "Dark flats" };
const NO_LIGHTS: RemoteSub[] = [];
const maxBytes = 512 * 1024 * 1024;
type Source = Selection["source"];
type NativeFrame = { id: string; name: string; size: number };
type NativePicker = {
  chooseCalibration(folder: boolean): Promise<{ files?: NativeFrame[]; error?: string }>;
  readCalibration(id: string, offset: number): Promise<{ bytes?: Uint8Array<ArrayBuffer>; error?: string }>;
  releaseCalibration(): Promise<void>;
};
type RemoteFrame = { root: string; path: string; name: string; size: number; filter?: string; date?: string; exposure?: number; sub?: RemoteSub };
type Drive = { id: string; label: string };
const nativePicker = () => Platform.OS === "web"
  ? (window as typeof window & { starparty?: NativePicker }).starparty : undefined;
const folderOf = (frame: RemoteFrame) => frame.path.slice(0, frame.path.lastIndexOf("/"));

function Choice({ title, active, onPress, disabled = false, checkbox = false, primary = false }: {
  title: string; active?: boolean; onPress: () => void; disabled?: boolean; checkbox?: boolean; primary?: boolean;
}) {
  return <Pressable testID={primary ? "calibration-save" : active ? "calibration-selected-choice" : undefined}
    accessibilityRole={checkbox ? "checkbox" : "button"} aria-checked={checkbox ? !!active : undefined}
    accessibilityState={checkbox ? { checked: active, disabled } : { selected: active, disabled }}
    disabled={disabled} onPress={onPress} style={[styles.ghost, { marginTop: 0, alignItems: "flex-start", minHeight: 44, minWidth: 44, justifyContent: "center" },
      active && { borderColor: colors.acc }, primary && { backgroundColor: colors.acc }, disabled && { opacity: 0.5 }]}>
    <Text style={[styles.ghostText, active && { color: colors.acc }, primary && { color: colors.priInk, fontWeight: "700" }]}>{checkbox && (active ? "☑︎  " : "☐  ")}{title}</Text>
  </Pressable>;
}

async function loadHostFile(kind: CalibrationKind, drive: string, frame: RemoteFrame): Promise<Blob> {
  const q = new URLSearchParams({ kind, drive, root: frame.root, folder: folderOf(frame), path: frame.path });
  const token = await getToken();
  const response = await fetch((await getServer()) + "/host/api/asiair/calibration/frame?" + q,
    { ...fetchCredentials(), headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).detail;
    throw new Error(typeof detail === "string" ? detail : `Could not read ${frame.name} from the ASIAIR.`);
  }
  const data = await response.blob();
  if (data.size !== frame.size) throw new Error(`${frame.name} changed. Refresh the folder and select it again.`);
  return data;
}

export function CalibrationPicker({ rigId, initialFilter = "", kinds = CALIBRATION_KINDS, lights = NO_LIGHTS, onChange, sheet = false }: {
  rigId?: number; initialFilter?: string; kinds?: readonly CalibrationKind[]; lights?: RemoteSub[];
  onChange?: (rows: Selection[]) => void; sheet?: boolean;
}) {
  const connection = useAsiair();
  const host = Platform.OS === "web" && Boolean(document.querySelector('meta[name="starparty-local-host"]'));
  const [kind, setKind] = useState(kinds[0]);
  const [filter, setFilter] = useState(initialFilter);
  const [rows, setRows] = useState<Selection[]>([]);
  const [mode, setMode] = useState<Source | null>(null);
  const [master, setMaster] = useState(false);
  const [local, setLocal] = useState<NativeFrame[]>([]);
  const [remote, setRemote] = useState<RemoteFrame[]>([]);
  const [drive, setDrive] = useState("");
  const [drives, setDrives] = useState<Drive[]>([]);
  const [folder, setFolder] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [lightWarnings, setLightWarnings] = useState<string[]>([]);
  const [loaded, setLoaded] = useState(false);
  const picker = nativePicker();
  const saved = rows.find((row) => row.kind === kind && row.filter === key(filter));
  const source = mode ?? saved?.source ?? "auto";
  const choices = remote.filter((frame) => folderOf(frame) === folder);
  const picked = choices.filter((frame) => selected.includes(frame.path));
  const filters = [...new Set([...rows.map((row) => row.filter), ...lights.map((light) => key(light.meta.filter))])];
  const path = rigId ? calibrationEndpoint(rigId) : "";
  const filteredLights = lights.filter((light) => key(light.meta.filter) === key(filter));

  useEffect(() => {
    if (!path) return;
    let active = true;
    setLoaded(false);
    api(path).then((data) => {
      if (!active) return;
      setRows(data.selections);
      onChange?.(data.selections);
      setLoaded(true);
    }).catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [path]);

  useEffect(() => {
    if (source !== "asiair" || !host) return;
    let active = true;
    api("/host/api/asiair").then((status) => {
      if (!active) return;
      setDrives(status.state === "connected" && !status.drives.length
        ? [{ id: "", label: "Connected storage" }] : status.drives);
      setDrive(status.drive ?? status.drives[0]?.id ?? "");
    }).catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [source, host]);

  useEffect(() => {
    setLightWarnings((prev) => (prev.length ? [] : prev));
    if (!saved || !filteredLights.length) return;
    let active = true;
    const setups = filteredLights.map(({ meta }) => ({
      filter: meta.filter, camera: meta.instrument, shape: meta.width && meta.height ? [meta.width, meta.height] : undefined,
      xbin: meta.binning, ybin: meta.ybin, gain: meta.gain, offset: meta.offset, temp: meta.ccdTemp,
      exptime: meta.exptime, bayer: meta.bayer,
    }));
    const unique = [...new Map(setups.map((setup) => [JSON.stringify(setup), setup])).values()];
    api(`${path}/${kind}/check`, { method: "POST", body: JSON.stringify({ filter_name: key(filter), lights: unique.slice(0, 32) }) })
      .then((data) => { if (active) setLightWarnings(data.warnings); })
      .catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [saved, kind, filter, path, lights]);

  function reset() {
    setMode(null);
    setMaster(false);
    setLocal([]);
    setRemote([]);
    setSelected([]);
    setFolder("");
    setError("");
  }

  async function run(label: string, action: () => Promise<void>) {
    setBusy(label);
    setError("");
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function browse(driveId: string) {
    setRemote([]);
    setFolder("");
    setSelected([]);
    await run("Reading ASIAIR folders…", async () => {
      const useHost = host && connection.phase !== "connected";
      const rows: RemoteFrame[] = useHost
        ? (await api(`/host/api/asiair/calibration?kind=${kind}&drive=${encodeURIComponent(driveId)}`)).frames
        : (await asiair.calibrationFrames(kind, driveId))
          .map((sub) => ({ ...sub, filter: sub.meta.filter, exposure: sub.meta.exptime,
            date: sub.meta.dateObs ?? (sub.capturedAt ? new Date(sub.capturedAt).toISOString() : undefined), sub }));
      setRemote(rows);
      const folders = [...new Set(rows.map(folderOf))];
      if (folders.length === 1) setFolder(folders[0]);
      if (!rows.length) setError(`No ${labels[kind].toLowerCase()} found on this drive.`);
    });
  }

  async function choose(folder: boolean) {
    if (picker?.chooseCalibration) {
      await run("Choosing files…", async () => {
        const result = await picker.chooseCalibration(folder);
        if (result.error) throw new Error(result.error);
        if (result.files?.length) setLocal(result.files);
      });
      return;
    }
    if (isDesktopHostShell()) return;
    await run("Choosing files…", async () => {
      const result = await DocumentPicker.getDocumentAsync({ multiple: true, copyToCacheDirectory: true });
      if (result.canceled) return;
      setLocal((result.assets || []).map((file, index) => ({ id: file.uri || `phone-${index}`, name: file.name || `frame-${index + 1}`, size: file.size || 0 })));
    });
  }

  async function save() {
    await run("Saving calibration…", async () => {
      const frames = source === "local" ? local : picked;
      if (source !== "auto" && (!frames.length || frames.length > 32 || frames.reduce((n, f) => n + f.size, 0) > maxBytes)) {
        throw new Error("Select 1–32 files with a combined size of up to 512 MiB.");
      }
      let next = rows.filter((row) => row.kind !== kind || row.filter !== key(filter));
      if (source === "auto") {
        await api(`${path}/${kind}?filter_name=${encodeURIComponent(key(filter))}`, { method: "DELETE" });
      } else {
        const form = multipartFields({ source, filter_name: key(filter), master: String(source === "local" && master) });
        if (source === "local" && picker) {
          for (const file of local) {
            const parts: Uint8Array<ArrayBuffer>[] = [];
            let offset = 0;
            while (offset < file.size) {
              const chunk = await picker.readCalibration(file.id, offset);
              if (!chunk.bytes?.length) throw new Error(chunk.error || `Could not read ${file.name}.`);
              offset += chunk.bytes.length;
              parts.push(chunk.bytes);
            }
            form.append("files", new Blob(parts), file.name);
          }
        } else if (source === "local") {
          for (const file of local) {
            const response = await fetch(file.id, { credentials: "omit" });
            form.append("files", await response.blob(), file.name);
          }
        } else {
          for (const frame of picked) {
            const data = frame.sub ? await asiair.readCalibration(kind, frame.sub) : await loadHostFile(kind, drive, frame);
            form.append("files", data, frame.name);
          }
        }
        const record = await api(`${path}/${kind}`, { method: "PUT", body: form });
        next = [...next, record];
      }
      if (source === "local") await picker?.releaseCalibration();
      setRows(next);
      onChange?.(next);
      reset();
    });
  }

  const sourceLabels = sheet
    ? { auto: rows.length ? "Skip" : "Auto", local: "Local files", asiair: "ASIAIR" }
    : { auto: rows.length ? "Skip" : "Auto", local: "Local computer files", asiair: "Manual ASIAIR selection" };
  const connected = connection.phase === "connected";
  const availableDrives = connected ? [...new Set(connection.calibration[kind].map((sub) => sub.share))]
    .map((share) => ({ id: share, label: share })) : drives;

  return <View style={[sheet ? { gap: 8 } : styles.card, { gap: sheet ? 8 : 12 }]} testID="calibration-picker">
    {sheet ? null : <Text accessibilityRole="header" style={[styles.stepTitle, { fontSize: 20, fontWeight: "700" }]}>Calibration sources</Text>}
    {!rigId ? <Text style={styles.mutedSmall}>Save or choose an imaging rig to set its calibration sources.</Text> : <>
      {sheet || kinds.length === 1 ? null : <View style={{ flexDirection: "row", gap: 8, flexWrap: "wrap" }}>
        {kinds.map((value) => <Choice key={value} title={labels[value]} active={value === kind} disabled={!!busy}
          onPress={() => { reset(); setKind(value); }} />)}
      </View>}
      <View style={{ gap: 6 }}>
        <Text style={styles.mutedSmall}>Source</Text>
        <View style={{ flexDirection: "row", gap: 8, flexWrap: "wrap" }}>
          {(Object.keys(sourceLabels) as Source[]).map((value) => <Choice key={value} title={sourceLabels[value]}
            active={source === value} disabled={!!busy || !loaded} onPress={() => { reset(); setMode(value); }} />)}
        </View>
      </View>
      <View style={{ gap: 6 }}>
        <Text style={styles.mutedSmall}>Filter</Text>
        {sheet ? null : <TextInput style={styles.input} accessibilityLabel="Calibration filter" placeholder="No filter"
        placeholderTextColor={colors.muted} value={filter} maxLength={100} editable={!busy}
        onChangeText={(value) => { reset(); setFilter(value); }} />}
      </View>
      {!!filters.length && <View style={{ flexDirection: "row", gap: 8, flexWrap: "wrap" }}>
        {filters.map((value) => <Choice key={value} title={value || "No filter"} active={value === key(filter)} disabled={!!busy}
          onPress={() => { reset(); setFilter(value); }} />)}
      </View>}
      {saved && source === saved.source && !sheet && <View style={{ gap: 4 }}>
        <Text testID="calibration-saved-status" style={[styles.okLine, isDesktopStarboard() && { color: "#9BE7C4" }]}>{saved.files.length} {saved.master ? "master" : "frames"} saved · {saved.filter || "No filter"}</Text>
        {saved.files.map((name, index) => <Text key={index} style={styles.mutedSmall}>{name}</Text>)}
        {saved.warnings.map((warning, index) => <Text key={index} style={styles.mutedSmall}>{warning}</Text>)}
      </View>}
      {lightWarnings.map((warning) => <Text key={warning} style={styles.error}>{warning}</Text>)}
      {source === "local" && (picker?.chooseCalibration ? <>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          <Choice title="Choose files" onPress={() => void choose(false)} disabled={!!busy} />
          <Choice title="Choose folder" onPress={() => void choose(true)} disabled={!!busy} />
        </View>
        <Choice title="Use a prepared master" checkbox active={master} onPress={() => setMaster(!master)} disabled={!!busy} />
        {local.map((file) => <Text key={file.id} style={styles.mutedSmall}>{file.name}</Text>)}
      </> : isDesktopHostShell() ? <Text style={styles.mutedSmall}>Open the Windows desktop app to choose local files.</Text> : <>
        <Choice title={sheet ? "Choose files" : "Choose files from this iPhone"} onPress={() => void choose(false)} disabled={!!busy} />
        {local.map((file) => <Text key={file.id} style={styles.mutedSmall}>{file.name}</Text>)}
      </>)}
      {source === "asiair" && <>
        <Text style={styles.mutedSmall}>Read-only. Selected frames are copied to your rig library.</Text>
        {!connected && !availableDrives.length && <Text style={styles.mutedSmall}>Connect to the ASIAIR in Equipment or the upload wizard, then reopen this picker.</Text>}
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          {availableDrives.map((item) => <Choice key={item.id} title={item.label} active={item.id === drive} disabled={!!busy}
            onPress={() => { setDrive(item.id); void browse(item.id); }} />)}
        </View>
        {[...new Set(remote.map(folderOf))].map((value) => <Choice key={value} title={value} active={folder === value} disabled={!!busy}
          onPress={() => { setFolder(value); setSelected([]); }} />)}
        {folder && <Text style={styles.mutedSmall} accessibilityLiveRegion="polite">{selected.length} of {choices.length} frames selected</Text>}
        {choices.map((frame) => <Choice key={frame.path} active={selected.includes(frame.path)} checkbox disabled={!!busy}
          title={`${frame.name}\n${frame.filter || "No filter"} · ${frame.date?.slice(0, 10) || "Date unavailable"} · ${frame.exposure != null ? frame.exposure + "s" : "Exposure unavailable"}`}
          onPress={() => setSelected(selected.includes(frame.path) ? selected.filter((id) => id !== frame.path) : [...selected, frame.path])} />)}
      </>}
      {sheet ? null : <Text style={styles.mutedSmall}>{rows.length ? "Only picked frames apply. Clear all selections to restore Auto." : "Star Party automatically matches calibration frames until you save a selection."}</Text>}
      {((source === "auto" && saved) || (source === "local" && local.length > 0) || (source === "asiair" && picked.length > 0)) &&
        <Choice title={source === "auto" ? rows.length === 1 ? "Clear selection and use Auto" : "Clear selection" : "Save selection"} primary={source !== "auto"} disabled={!!busy}
          onPress={() => void save()} />}
      {saved && !sheet && <Text style={styles.mutedSmall}>Changes apply as new lights arrive.</Text>}
      {!!busy && <Text style={styles.okLine} accessibilityLiveRegion="polite">{busy}</Text>}
    </>}
    {!!error && <Text style={styles.error} accessibilityRole="alert">{error}</Text>}
  </View>;
}
