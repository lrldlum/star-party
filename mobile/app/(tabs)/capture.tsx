import * as DocumentPicker from "expo-document-picker";
import { File } from "expo-file-system";
import { useFocusEffect, useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Platform, Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { api, getServer, setServer, uploadFits } from "../../src/api";
import { clientGate } from "../../src/asiair/preuploadGate";
import { useEcosystemLabels } from "../../src/useEcosystem";
import { colors, font } from "../../src/theme";
import { withV5 } from "../../src/v5/withV5";
import { themedSheet } from "../../src/themedStyles";

type Item = { name: string; state: string; detail: string };

function Capture() {
  const router = useRouter();
  const gear = useEcosystemLabels();
  const [server, setServerValue] = useState("");
  const [host, setHost] = useState("");
  const [items, setItems] = useState<Item[]>([]);
  const [queue, setQueue] = useState<{ name: string; bytes: Uint8Array }[]>([]);
  const [message, setMessage] = useState("");
  const [gateOn, setGateOn] = useState(clientGate.enabled);
  const [skipped, setSkipped] = useState(0);
  const [skipReason, setSkipReason] = useState("");

  useFocusEffect(useCallback(() => { getServer().then(setServerValue); }, []));

  async function rememberServer() {
    await setServer(server.trim());
    setMessage("Server saved.");
  }

  async function pushFile(name: string, bytes: Uint8Array, force = false) {
    if (!force) {
      const decision = await clientGate.evaluateFile({
        read: async (offset, n) => bytes.subarray(offset, offset + n),
        size: bytes.length,
        frameType: "light",
        name,
      });
      if (!decision.accept) {
        const detail = decision.skipMessage || decision.reason || "Skipped before upload";
        setSkipped((n) => n + 1);
        setSkipReason(detail);
        setItems((current) => [{ name, state: "skipped", detail }, ...current]);
        return;
      }
    }
    setItems((current) => [{ name, state: "uploading", detail: "Sending to StackTogether" }, ...current]);
    try {
      await api("/api/health");
      const result = await uploadFits(name, bytes);
      setItems((current) => current.map((item) => item.name === name && item.state === "uploading"
        ? { name, state: result.deduped ? "duplicate" : "uploaded", detail: result.deduped ? "Already in the stack" : `Queued as sub ${result.sub_id}` }
        : item));
    } catch (err) {
      setQueue((current) => [...current, { name, bytes }]);
      const detail = err instanceof Error ? err.message : "Saved on this phone";
      setItems((current) => current.map((item) => item.name === name && item.state === "uploading"
        ? { name, state: "buffered", detail: `No path to the server. ${detail}` }
        : item));
      setMessage("Buffered on this phone. Rejoin a network that can reach StackTogether, then retry.");
    }
  }

  async function retry() {
    const pending = queue;
    setQueue([]);
    for (const item of pending) await pushFile(item.name, item.bytes);
  }

  async function importFits() {
    const picked = await DocumentPicker.getDocumentAsync({
      multiple: true,
      copyToCacheDirectory: true,
      type: ["image/fits", "image/tiff", "application/octet-stream", "*/*"],
    });
    if (picked.canceled) return;
    for (const asset of picked.assets) {
      // Native: read the picked file from disk (Expo's fetch does not read file:// URIs). Web: a blob: URL.
      const bytes = Platform.OS === "web" ? new Uint8Array(await (await fetch(asset.uri)).arrayBuffer()) : await new File(asset.uri).bytes();
      await pushFile(asset.name || "light.fits", bytes);
    }
  }

  async function connectShare() {
    if (Platform.OS === "web") {
      setMessage("This browser cannot open SMB on the ASIAIR. Import a light frame below, or use the iOS/Android dev build. Nothing writes to the ASIAIR.");
      return;
    }
    // Dev build: join the ASIAIR Wi-Fi, find it, list and copy subs over SMB (read-only).
    router.push({ pathname: "/asiair", params: host.trim() ? { host: host.trim() } : {} });
  }

  return (
    <ScrollView style={styles.screen}>
      <Text style={styles.title}>Capture</Text>
      <Text style={styles.muted}>Calibrated lights only. {gear.setup_prompt}</Text>
      <Text style={styles.label}>StackTogether server</Text>
      <TextInput style={styles.input} autoCapitalize="none" value={server} onChangeText={setServerValue} />
      <Pressable style={styles.ghost} onPress={rememberServer}><Text style={styles.ghostText}>Save server</Text></Pressable>
      <Text style={styles.label}>{gear.short} address</Text>
      <TextInput style={styles.input} autoCapitalize="none" placeholder="Device name or address" placeholderTextColor={colors.muted} value={host} onChangeText={setHost} />
      <Text style={styles.muted}>{gear.adapter === "folder" ? `Optional. ${gear.setup_prompt}` : `Optional. Leave blank on the ${gear.short} hotspot; the app finds it and its storage by itself.`}</Text>
      <Pressable style={styles.button} onPress={connectShare}><Text style={styles.buttonText}>{gear.connect}</Text></Pressable>
      <Pressable style={styles.ghost} onPress={() => { clientGate.setEnabled(!gateOn); setGateOn(!gateOn); }} testID="preupload-toggle">
        <Text style={styles.ghostText}>{gateOn ? "On" : "Off"} · Skip cloudy, trailed, or blank lights before upload</Text>
      </Pressable>
      <Text style={styles.muted} testID="preupload-skipped">Skipped before upload: {skipped}</Text>
      {skipReason ? <Text style={styles.note}>{skipReason}</Text> : null}
      <Pressable style={styles.ghost} onPress={importFits}><Text style={styles.ghostText}>Import light frames</Text></Pressable>
      <Text style={styles.muted}>Accepts .fit, .fits, .fts, .xisf, and 16-bit .tif/.tiff lights.</Text>
      {queue.length > 0 ? <Pressable style={styles.ghost} onPress={retry}><Text style={styles.ghostText}>Retry {queue.length} buffered</Text></Pressable> : null}
      {message ? <Text style={styles.note}>{message}</Text> : null}
      {items.map((item, index) => (
        <View key={`${item.name}-${index}`} style={styles.card}>
          <Text style={styles.cardTitle}>{item.name}</Text>
          <Text style={styles.muted}>{item.state} · {item.detail}</Text>
        </View>
      ))}
    </ScrollView>
  );
}

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: "transparent", padding: 16 },
  title: { color: colors.ink, fontSize: 32, fontFamily: font.sb },
  muted: { fontFamily: font.r, color: colors.muted, marginBottom: 8 },
  label: { fontFamily: font.r, color: colors.muted, marginTop: 10, marginBottom: 6 },
  input: { fontFamily: font.r, backgroundColor: colors.field, color: colors.ink, borderColor: colors.fieldLine, borderWidth: 1, borderRadius: 14, paddingHorizontal: 16, paddingVertical: 14 , fontSize: 16},
  button: { backgroundColor: colors.amber, borderRadius: 26, paddingHorizontal: 18, alignItems: "center", marginTop: 14 , minHeight: 52, justifyContent: "center", shadowColor: colors.pri, shadowOpacity: 0.3, shadowRadius: 10, shadowOffset: { width: 0, height: 6 }},
  buttonText: { color: colors.amberInk, fontFamily: font.b },
  ghost: { borderColor: colors.line, borderWidth: 1, borderRadius: 999, padding: 12, alignItems: "center", marginTop: 10 },
  ghostText: { fontFamily: font.r, color: colors.ink },
  note: { fontFamily: font.r, color: colors.teal, marginTop: 12 },
  card: { backgroundColor: colors.glass2, borderRadius: 16, padding: 12, marginTop: 8, borderWidth: 1, borderColor: colors.line },
  cardTitle: { color: colors.ink, fontFamily: font.sb },
}));

export default withV5(Capture, { art: "app" });
