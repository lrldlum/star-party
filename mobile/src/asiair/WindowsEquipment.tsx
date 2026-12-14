// My Equipment for the Windows desktop shell. Party uploads keep the wizard.
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { colors, font } from "../theme";
import {
  BUSY_PROMPT,
  EquipmentDevice,
  EquipmentResult,
  badgeAfterFind,
  connectUntilReady,
  equipmentIo,
  equipmentMessage,
  progressLabel,
  pullerDetail,
  pullerLabel,
} from "./windowsEquipment";

type ViewState = {
  pill: string;
  online: boolean;
  message: string;
  progress: string;
  canFix: boolean;
  devices: EquipmentDevice[];
  address: string;
  busy: boolean;
};

const empty: ViewState = {
  pill: "Checking…",
  online: false,
  message: "",
  progress: "",
  canFix: false,
  devices: [],
  address: "",
  busy: false,
};

export function WindowsEquipment() {
  const [view, setView] = useState<ViewState>(empty);
  const [advanced, setAdvanced] = useState(false);
  const viewRef = useRef(view);
  viewRef.current = view;
  const abortRef = useRef<AbortController | null>(null);
  const remembered = useRef("");
  const connected = useRef(false);
  const io = useRef(equipmentIo()).current;

  function patch(next: Partial<ViewState>) {
    setView((cur) => ({ ...cur, ...next }));
  }

  useEffect(() => {
    let stop = false;
    io.get("").then((body) => {
      if (stop || !body.device) return;
      const host = (body as { device?: { host?: string } }).device?.host || "";
      if (!host) return;
      remembered.current = host;
      setView((cur) => ({ ...cur, address: cur.address || host }));
    }).catch(() => {});
    return () => { stop = true; };
  }, [io]);

  useEffect(() => {
    let stop = false;
    async function tick() {
      if (stop || viewRef.current.busy) return;
      try {
        const body = await io.get("/status");
        if (stop || viewRef.current.busy) return;
        const label = pullerLabel(body);
        connected.current = label.online;
        const detail = pullerDetail(body);
        const live = body.state === "reconnecting" || body.state === "searching" || body.state === "connected";
        const line = [body.state === "connected" ? "" : label.label, detail].filter(Boolean).join(". ");
        patch({
          pill: label.label,
          online: label.online,
          message: live && line ? line : viewRef.current.message,
        });
      } catch {
        if (!stop && !viewRef.current.busy) patch({ pill: "Disconnected", online: false });
      }
    }
    void tick();
    const id = setInterval(() => { void tick(); }, 4000);
    return () => { stop = true; clearInterval(id); };
  }, [io]);

  async function report(error: string | undefined) {
    patch({ message: equipmentMessage(error), canFix: false });
    if (error !== "not_found" && error !== "shares") return;
    try {
      const firewall = await io.get("/firewall");
      if (firewall.error) {
        patch({ message: equipmentMessage(String(firewall.error)), canFix: firewall.error === "firewall" });
      }
    } catch { /* the first message stays */ }
  }

  function begin(action: string) {
    const controller = new AbortController();
    abortRef.current = controller;
    const started = Date.now();
    const hold = { current: false };
    patch({ busy: true, progress: action, message: "", canFix: false });
    const id = setInterval(() => {
      if (!hold.current) patch({ progress: progressLabel(action, (Date.now() - started) / 1000) });
    }, 1000);
    return {
      signal: controller.signal,
      cancelled: () => controller.signal.aborted,
      hold,
      stop: () => {
        clearInterval(id);
        abortRef.current = null;
        patch({ busy: false, progress: "" });
      },
    };
  }

  async function cancel() {
    const controller = abortRef.current;
    controller?.abort();
    try { await io.post("/cancel", {}); } catch { /* the probe is already gone */ }
    patch({ busy: false, progress: "", message: "Cancelled." });
  }

  async function connect(address: string) {
    const run = begin("Connecting…");
    try {
      const result = await connectUntilReady(
        (value) => io.post("/connect", { address: value }, run.signal),
        address,
        {
          cancelled: run.cancelled,
          onStatus: (text) => { run.hold.current = true; patch({ progress: text, pill: "Busy" }); },
        },
      );
      if (result.cancelled) return;
      if (result.busyExhausted) {
        patch({ pill: "Busy", online: false, message: BUSY_PROMPT });
        return;
      }
      if (!result.host) {
        const label = pullerLabel({ state: connected.current ? "connected" : "idle" });
        patch({ pill: label.label, online: label.online });
        await report(result.error);
        return;
      }
      remembered.current = result.host;
      connected.current = true;
      patch({ address: result.host, pill: "Connected", online: true, message: `Connected to ${result.host}.`, devices: [] });
    } catch {
      if (run.cancelled()) return;
      patch({
        pill: connected.current ? "Connected" : "Disconnected",
        online: connected.current,
        message: "Star Party could not check the ASIAIR. Try again.",
      });
    } finally {
      run.stop();
    }
  }

  async function showPuller() {
    try {
      const body = await io.get("/status");
      const label = badgeAfterFind(body);
      connected.current = label.online;
      const detail = pullerDetail(body);
      patch({ pill: label.label, online: label.online, message: detail || viewRef.current.message });
    } catch { /* the last pill stays */ }
  }

  async function find() {
    const run = begin("Searching for ASIAIR…");
    patch({ devices: [] });
    try {
      const result: EquipmentResult = await io.post("/discover", {}, run.signal);
      if (run.cancelled()) return;
      const devices = result.devices || [];
      if (!devices.length) await report(result.error);
      else patch({ devices, message: "" });
      await showPuller();
    } catch {
      if (run.cancelled()) return;
      patch({ message: "Star Party could not check the ASIAIR. Try again." });
    } finally {
      run.stop();
    }
  }

  async function fixFirewall() {
    const run = begin("Updating firewall…");
    patch({ message: "Approve the Windows permission prompt to update the firewall." });
    try {
      const result = await io.post("/firewall", {}, run.signal);
      patch({
        message: result.ok
          ? "Firewall rules updated. Select Find ASIAIR to try again."
          : "Windows could not update the firewall. Administrator approval is required.",
        canFix: !result.ok,
      });
    } catch {
      if (!run.cancelled()) patch({ message: "Star Party could not check the ASIAIR. Try again.", canFix: true });
    } finally {
      run.stop();
    }
  }

  return (
    <ScrollView style={styles.screen} contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled" testID="windows-equipment">
      <View style={styles.header}>
        <Text style={styles.title} accessibilityRole="header">My Equipment</Text>
        <Text style={[styles.pill, view.online && styles.pillOn]} accessibilityRole="text" testID="equipment-status">{view.pill}</Text>
      </View>
      <View style={styles.card}>
        <Pressable style={styles.primary} onPress={() => { void find(); }} disabled={view.busy} testID="equipment-find">
          <Text style={styles.primaryText}>Find ASIAIR</Text>
        </Pressable>
        <View testID="equipment-devices" accessibilityLabel="Found ASIAIR devices">
          {view.devices.map((device) => (
            <View key={device.host} style={styles.device}>
              <Text style={styles.body}>{(device.name || "ASIAIR") + " · " + device.host}</Text>
              <Pressable onPress={() => { void connect(device.host); }} disabled={view.busy} accessibilityLabel={"Connect to " + device.host} testID={"equipment-connect-" + device.host}>
                <Text style={styles.link}>Connect</Text>
              </Pressable>
            </View>
          ))}
        </View>
        <Pressable onPress={() => setAdvanced((open) => !open)} disabled={view.busy} testID="equipment-advanced" accessibilityRole="button">
          <Text style={styles.link}>Advanced</Text>
        </Pressable>
        {advanced ? (
          <View testID="equipment-manual">
            <Text style={styles.label}>ASIAIR address</Text>
            <TextInput
              style={styles.input}
              value={view.address}
              onChangeText={(address) => patch({ address })}
              autoCapitalize="none"
              autoCorrect={false}
              placeholder="192.0.2.10"
              placeholderTextColor={colors.ink3}
              testID="equipment-address"
              editable={!view.busy}
            />
            <Pressable style={styles.primary} onPress={() => { void connect(view.address); }} disabled={view.busy || !view.address.trim()} testID="equipment-connect">
              {view.busy && !view.progress.startsWith("Searching") ? <ActivityIndicator color={colors.priInk} /> : <Text style={styles.primaryText}>Connect</Text>}
            </Pressable>
          </View>
        ) : null}
        {view.progress ? <Text style={styles.progress} testID="equipment-progress">{view.progress}</Text> : null}
        {view.message ? <Text style={styles.message} testID="equipment-message">{view.message}</Text> : null}
        {view.busy ? (
          <Pressable style={styles.ghost} onPress={() => { void cancel(); }} testID="equipment-cancel">
            <Text style={styles.ghostText}>Cancel</Text>
          </Pressable>
        ) : null}
        {view.canFix ? (
          <Pressable style={styles.ghost} onPress={() => { void fixFirewall(); }} testID="equipment-firewall">
            <Text style={styles.ghostText}>Allow through Windows Firewall</Text>
          </Pressable>
        ) : null}
      </View>
    </ScrollView>
  );
}

const styles = {
  screen: { flex: 1 },
  content: { padding: 24, paddingBottom: 48, maxWidth: 720 },
  header: { flexDirection: "row" as const, alignItems: "center" as const, justifyContent: "space-between" as const, marginBottom: 16 },
  title: { color: colors.ink, fontFamily: font.b, fontSize: 28 },
  pill: { color: colors.ink2, fontFamily: font.sb, fontSize: 14, borderWidth: 1, borderColor: colors.line, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 6 },
  pillOn: { color: colors.priInk, backgroundColor: colors.pri, borderColor: colors.pri },
  card: { backgroundColor: colors.surf, borderRadius: 16, borderWidth: 1, borderColor: colors.line, padding: 20, gap: 12 },
  primary: { backgroundColor: colors.pri, borderRadius: 28, minHeight: 48, alignItems: "center" as const, justifyContent: "center" as const },
  primaryText: { color: colors.priInk, fontFamily: font.b, fontSize: 16 },
  label: { color: colors.ink2, fontFamily: font.m, fontSize: 13, marginTop: 8 },
  input: { color: colors.ink, fontFamily: font.r, fontSize: 16, borderWidth: 1, borderColor: colors.line, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 12, backgroundColor: colors.bg },
  body: { color: colors.ink, fontFamily: font.r, fontSize: 15, flex: 1 },
  link: { color: colors.pri, fontFamily: font.sb, fontSize: 15 },
  device: { flexDirection: "row" as const, alignItems: "center" as const, gap: 12, paddingVertical: 8 },
  progress: { color: colors.pri, fontFamily: font.m, fontSize: 14 },
  message: { color: colors.ink2, fontFamily: font.r, fontSize: 15, lineHeight: 22 },
  ghost: { borderWidth: 1, borderColor: colors.line, borderRadius: 28, minHeight: 44, alignItems: "center" as const, justifyContent: "center" as const },
  ghostText: { color: colors.ink, fontFamily: font.sb, fontSize: 15 },
};
