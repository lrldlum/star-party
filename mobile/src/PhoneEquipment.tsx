// My Equipment for iPhone: visual optical train, calibration status chips, Test Connection, Save Rig.
import { useRouter } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { Modal, Pressable, Text, View } from "react-native";
import { api } from "./api";
import { useEcosystemLabels } from "./useEcosystem";
import { asiair, useAsiair } from "./asiair/rn/controller";
import { calibrationEndpoint } from "./calibrationSelection";
import { font } from "./theme";
import { phone } from "./phoneTokens";
import { themedSheet } from "./themedStyles";
import { AppearanceToggle } from "./Appearance";
import { OpticalTrain, type TrainSlot } from "./OpticalTrain";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";
import { CalibrationDetailSheet } from "./CalibrationDetailSheet";
import { RIG_CALIBRATION_KINDS, calibrationChipLabel, rigCalibrationStatus, type SavedCalibration } from "./rigCalibrationStatus";
import type { CalibrationKind } from "./asiair/names";

type Rig = {
  id: number;
  name?: string;
  is_default?: boolean;
  camera?: { model?: string; color?: string; pixel_um?: number };
  telescope?: { model?: string; aperture_mm?: number; focal_mm?: number };
  mount?: { model?: string };
  filter?: { model?: string } | null;
  rotator?: { model?: string } | null;
  computer?: { model?: string } | null;
};

export function PhoneEquipment() {
  const router = useRouter();
  const asiairState = useAsiair();
  const gear = useEcosystemLabels();
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [rigId, setRigId] = useState<number | undefined>();
  const [rows, setRows] = useState<SavedCalibration[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [calKind, setCalKind] = useState<CalibrationKind | null>(null);
  const online = asiairState.phase === "connected";
  const discovering = asiairState.phase === "discovering";
  const pill = online ? "Connected" : discovering ? "Searching…" : "Disconnected";

  function reloadRigs(alive: () => boolean = () => true) {
    api("/api/me/rigs").then((body) => {
      if (!alive()) return;
      const list = (body?.rigs || []) as Rig[];
      setRigs(list);
      const current = list.find((row) => row.id === rigId) || list.find((row) => row.is_default) || list[0];
      if (current?.id) setRigId(current.id);
    }).catch(() => {});
  }

  useEffect(() => {
    let live = true;
    reloadRigs(() => live);
    return () => { live = false; };
  }, []);

  useEffect(() => {
    if (!rigId) return;
    let live = true;
    api(calibrationEndpoint(rigId)).then((body) => { if (live) setRows(body.selections || []); }).catch(() => { if (live) setRows([]); });
    return () => { live = false; };
  }, [rigId]);

  const rig = rigs.find((row) => row.id === rigId);
  const rotatorModel = rig?.rotator?.model?.trim() || "";
  const slots: TrainSlot[] = useMemo(() => {
    const scope = rig?.telescope?.model?.trim();
    const camera = rig?.camera?.model?.trim();
    const mount = rig?.mount?.model?.trim();
    const computer = rig?.computer?.model?.trim() || gear.short;
    const next: TrainSlot[] = [
      {
        key: "telescope",
        title: "Telescope",
        line: scope || "No telescope",
        spec: scope && rig?.telescope?.focal_mm ? `${rig.telescope.focal_mm} mm · ${rig.telescope.aperture_mm || "—"} mm` : "Not set",
      },
      {
        key: "camera",
        title: "Camera",
        line: camera || "Not set",
        spec: camera ? `${(rig?.camera?.color || "osc").toUpperCase()}${rig?.camera?.pixel_um ? ` · ${rig.camera.pixel_um} µm` : ""}` : "Not set",
      },
      {
        key: "mount",
        title: "Mount",
        line: mount || "Not set",
        spec: mount ? "Ready" : "Not set",
      },
      {
        key: "computer",
        title: "Computer",
        line: computer,
        spec: online ? "Connected" : "Disconnected",
      },
    ];
    next.push({
      key: "rotator",
      title: rotatorModel ? "Rotator" : "+ Rotator",
      line: rotatorModel || "Optional",
      spec: rotatorModel ? "Camera rotator" : "Tap to add",
      dim: !rotatorModel,
    });
    return next;
  }, [rig, gear.short, online, rotatorModel]);

  return (
    <View style={styles.screen} testID="phone-equipment">
      <View style={styles.header}>
        <Text style={styles.heading} accessibilityRole="header">My Equipment</Text>
        <View style={styles.headerRight}>
          <View style={styles.status} testID="equipment-status">
            <View style={[styles.dot, { backgroundColor: online ? phone.ready : phone.muted }]} />
            <Text style={styles.support}>{pill}</Text>
          </View>
          <Pressable
            style={styles.refresh}
            onPress={() => { reloadRigs(); void asiair.discover(); }}
            accessibilityRole="button"
            accessibilityLabel="Refresh equipment"
            testID="equipment-refresh"
          >
            <Text style={styles.refreshText}>↻</Text>
          </Pressable>
          <AppearanceToggle compact />
        </View>
      </View>

      <Pressable style={styles.picker} onPress={() => setPickerOpen(true)} testID="rig-picker" accessibilityRole="button">
        <Text style={styles.pickerText} numberOfLines={1}>{rig?.name || "No imaging rig saved"} ⌄</Text>
      </Pressable>

      <OpticalTrain slots={slots} onPress={() => router.push((rigId ? `/profile/rig?id=${rigId}` : "/profile/rig") as never)} />

      <View style={styles.calRow} accessibilityLabel="Calibration status">
        {RIG_CALIBRATION_KINDS.map((item) => {
          const meta = rigCalibrationStatus(rows, item.kind, item.title);
          return (
            <Pressable
              key={item.kind}
              style={styles.calChip}
              onPress={() => setCalKind(item.kind)}
              testID={`calibration-card-${item.kind}`}
              accessibilityRole="button"
              accessibilityLabel={calibrationChipLabel(meta)}
            >
              <View style={[styles.check, meta.ready ? styles.checkOn : styles.checkOff]}>
                {meta.ready ? <Text style={styles.checkText}>✓</Text> : null}
              </View>
              <Text style={styles.calTitle} numberOfLines={1}>{item.title}</Text>
              <Text style={styles.calDate} numberOfLines={1}>{meta.ready ? (meta.capturedLabel || "Uploaded") : "Missing"}</Text>
            </Pressable>
          );
        })}
      </View>

      <View style={styles.actions}>
        <Pressable
          style={styles.outline}
          onPress={() => { void asiair.discover(); }}
          disabled={discovering}
          accessibilityRole="button"
          accessibilityLabel={gear.find}
          testID="equipment-find"
        >
          <Text style={styles.outlineText}>{discovering ? "Searching…" : "Test Connection"}</Text>
          {/* default Find ASIAIR */}
        </Pressable>
        <Pressable
          style={styles.save}
          onPress={() => router.push((rigId ? `/profile/rig?id=${rigId}` : "/profile/rig") as never)}
          accessibilityRole="button"
          testID="save-rig"
        >
          <Text style={styles.saveText}>Save Rig</Text>
        </Pressable>
      </View>
      {asiairState.error ? <Text style={styles.error}>{asiairState.error}</Text> : null}
      {gear.setup_prompt ? <Text style={styles.hint} testID="equipment-setup-prompt" numberOfLines={1}>{gear.setup_prompt}</Text> : null}

      <Modal visible={pickerOpen} transparent animationType="fade" onRequestClose={() => setPickerOpen(false)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <Pressable style={styles.scrim} onPress={() => setPickerOpen(false)}>
          <View style={styles.sheet}>
            {rigs.map((row) => (
              <Pressable key={row.id} style={styles.sheetRow} onPress={() => { setRigId(row.id); setPickerOpen(false); }}>
                <Text style={styles.sheetText}>{row.name || `Rig ${row.id}`}</Text>
              </Pressable>
            ))}
            <Pressable style={styles.sheetRow} onPress={() => { setPickerOpen(false); router.push("/profile/rig"); }}>
              <Text style={styles.sheetText}>Add or edit rig</Text>
            </Pressable>
          </View>
        </Pressable>
      </Modal>

      <CalibrationDetailSheet
        visible={!!calKind}
        kind={calKind}
        rigId={rigId}
        onClose={() => setCalKind(null)}
        onChange={setRows}
      />
    </View>
  );
}

const styles = themedSheet(() => ({
  screen: { flex: 1, height: "100%", minHeight: 0, backgroundColor: phone.canvas, paddingHorizontal: 4, paddingTop: 4, paddingBottom: 6, gap: 8 },
  header: { height: 32, flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  heading: { color: phone.ink, fontFamily: font.b, fontSize: 20, fontWeight: "700" },
  headerRight: { flexDirection: "row", alignItems: "center", gap: 6 },
  status: { flexDirection: "row", alignItems: "center", gap: 6, backgroundColor: phone.selected, borderRadius: 13, paddingHorizontal: 8, height: 26 },
  support: { color: phone.body, fontFamily: font.m, fontSize: 11 },
  refresh: { width: 28, height: 28, borderRadius: 14, borderWidth: 1, borderColor: phone.line, alignItems: "center", justifyContent: "center" },
  refreshText: { color: phone.ink, fontSize: 14 },
  picker: { alignSelf: "flex-start", height: 28, paddingHorizontal: 10, borderRadius: 14, backgroundColor: phone.surface, borderWidth: 1, borderColor: phone.line, justifyContent: "center" },
  pickerText: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
  calRow: { flexDirection: "row", gap: 8 },
  calChip: { flex: 1, minWidth: 0, minHeight: 44, backgroundColor: phone.surface, borderRadius: 12, paddingHorizontal: 8, paddingVertical: 6, borderWidth: 1, borderColor: phone.line, flexDirection: "row", alignItems: "center", gap: 6 },
  check: { width: 18, height: 18, borderRadius: 9, alignItems: "center", justifyContent: "center" },
  checkOn: { backgroundColor: phone.ready },
  checkOff: { borderWidth: 1.5, borderColor: phone.muted, backgroundColor: "transparent" },
  checkText: { color: "#FFFFFF", fontSize: 11, fontFamily: font.b },
  calTitle: { color: phone.ink, fontFamily: font.b, fontSize: 11 },
  calDate: { color: phone.muted, fontFamily: font.m, fontSize: 10, flex: 1 },
  actions: { flexDirection: "row", alignItems: "center", gap: 8, marginTop: "auto" },
  outline: { height: 32, paddingHorizontal: 14, borderRadius: 16, borderWidth: 1, borderColor: phone.line, justifyContent: "center" },
  outlineText: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
  save: { height: 32, paddingHorizontal: 14, borderRadius: 16, backgroundColor: "#f5b841", justifyContent: "center" },
  saveText: { color: "#1a1208", fontFamily: font.b, fontSize: 12 },
  error: { color: phone.live, fontFamily: font.r, fontSize: 11 },
  hint: { color: phone.muted, fontFamily: font.r, fontSize: 10 },
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", padding: 24 },
  sheet: { backgroundColor: phone.surface, borderRadius: 12, padding: 8 },
  sheetRow: { minHeight: 36, justifyContent: "center", paddingHorizontal: 10 },
  sheetText: { color: phone.ink, fontFamily: font.sb, fontSize: 13 },
  dot: { width: 8, height: 8, borderRadius: 4 },
}));
