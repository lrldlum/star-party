import { useRouter } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { ActivityIndicator, ImageBackground, Modal, Pressable, ScrollView, Text, View, useWindowDimensions } from "react-native";
import { asiair, useAsiair } from "../src/asiair/rn/controller";
import { CONNECT_DEVICES, OTHER_SOURCES, deviceIndex, readLastDevice, writeLastDevice } from "../src/connectDevices";
import { DeviceArt } from "../src/DeviceArt";
import { lockLandscape, lockPortrait } from "../src/landscapeLock";
import { listMyParties } from "../src/parties";
import { getServer } from "../src/api";
import { probeServer } from "../src/serverConfig";
import { ReconnectBanner, useReconnecting } from "../src/ReconnectBanner";
import { AppearanceToggle } from "../src/Appearance";
import { phone } from "../src/phoneTokens";
import { font } from "../src/theme";
import { themedSheet } from "../src/themedStyles";
import { TabErrorBoundary } from "../src/TabErrorBoundary";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "../src/modalOrientations";
import { bg } from "../src/v5/art";

function ConnectScreen() {
  const router = useRouter();
  const { width, height } = useWindowDimensions();
  const asiairState = useAsiair();
  const start = deviceIndex(readLastDevice());
  const [index, setIndex] = useState(start);
  const [toast, setToast] = useState("");
  const [help, setHelp] = useState(false);
  const device = CONNECT_DEVICES[index] || CONNECT_DEVICES[0];
  const [busy, setBusy] = useState(false);
  const connecting = busy || asiairState.phase === "discovering";
  const pageW = Math.max(280, width);
  const heroH = Math.round(height * 0.38);
  const offline = useReconnecting();

  useEffect(() => { void lockPortrait(); }, []);
  const dots = useMemo(() => CONNECT_DEVICES.map((_, i) => i === index), [index]);

  async function connect() {
    setToast("");
    setBusy(true);
    writeLastDevice(device.id);
    const started = Date.now();
    const ok = await asiair.discover();
    const wait = 700 - (Date.now() - started);
    if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
    if (!ok) {
      setBusy(false);
      setToast("Could not connect. Check Wi-Fi and try again.");
      return;
    }
    setBusy(false);
    await lockLandscape();
    try {
      const mine = await listMyParties();
      if (mine[0]?.id) {
        router.replace({ pathname: "/party/[id]", params: { id: String(mine[0].id) } });
        return;
      }
    } catch { /* fall through */ }
    router.replace("/party");
  }

  return (
    <ImageBackground source={bg.app} style={styles.screen} imageStyle={styles.bg} testID="connect-screen">
      <View style={styles.scrim} />
      <View style={styles.top}>
        <Text style={styles.kicker}>Connect to…</Text>
        <AppearanceToggle compact />
      </View>
      {offline ? (
        <View testID="connect-offline">
          <ReconnectBanner />
          <Pressable
            onPress={() => { void getServer().then((server) => probeServer(server)).catch(() => {}); }}
            accessibilityRole="button"
            accessibilityLabel="Retry"
            testID="connect-offline-retry"
            style={{ alignSelf: "center", minHeight: 36, paddingHorizontal: 14, justifyContent: "center" }}
          >
            <Text style={styles.helpText}>Retry</Text>
          </Pressable>
        </View>
      ) : null}
      <ScrollView
        horizontal
        contentOffset={{ x: start * pageW, y: 0 }}
        pagingEnabled
        showsHorizontalScrollIndicator={false}
        onMomentumScrollEnd={(event) => {
          const next = Math.round(event.nativeEvent.contentOffset.x / pageW);
          setIndex(Math.max(0, Math.min(CONNECT_DEVICES.length - 1, next)));
        }}
        testID="connect-carousel"
      >
        {CONNECT_DEVICES.map((item) => (
          <View key={item.id} style={[styles.card, { width: pageW }]} testID={`connect-card-${item.id}`}>
            <Text style={styles.title}>{item.name}</Text>
            <View style={{ height: heroH, width: "100%" }}>
              <DeviceArt kind={item.art} />
            </View>
            <Text style={styles.sub}>{item.subtitle}</Text>
          </View>
        ))}
      </ScrollView>
      <View style={styles.dots} testID="connect-dots">
        {dots.map((on, i) => <View key={CONNECT_DEVICES[i].id} style={[styles.dot, on && styles.dotOn]} />)}
      </View>
      {toast ? <Text style={styles.toast} testID="connect-toast">{toast}</Text> : null}
      <View style={styles.actions}>
        <Pressable style={styles.help} onPress={() => setHelp(true)} testID="connect-help" accessibilityRole="button" accessibilityLabel="Help">
          <Text style={styles.helpText}>Help</Text>
        </Pressable>
        <Pressable
          style={styles.connect}
          onPress={() => { void connect(); }}
          disabled={connecting}
          accessibilityRole="button"
          accessibilityLabel={connecting ? "Connecting" : `Connect ${device.name}`}
          testID="connect-button"
        >
          {connecting ? <ActivityIndicator color="#1a1208" /> : null}
          <Text style={styles.connectText}>{connecting ? "Connecting…" : "Connect"}</Text>
        </Pressable>
      </View>
      <Modal visible={help} transparent animationType="fade" onRequestClose={() => setHelp(false)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS, "portrait"]}>
        <Pressable style={styles.helpScrim} onPress={() => setHelp(false)}>
          <View style={styles.helpCard} testID="connect-help-card">
            <Text style={styles.helpTitle}>How to connect</Text>
            <Text style={styles.helpBody}>Join the device Wi-Fi or the same local network, then tap Connect. Star Party only reads the share.</Text>
            {device.id === "other" ? <Text style={styles.helpBody}>Other sources: {OTHER_SOURCES.join(", ")}.</Text> : null}
            <Pressable onPress={() => setHelp(false)} style={styles.helpClose}><Text style={styles.helpText}>Done</Text></Pressable>
          </View>
        </Pressable>
      </Modal>
    </ImageBackground>
  );
}

export default function ConnectRoute() {
  return <TabErrorBoundary name="Connect"><ConnectScreen /></TabErrorBoundary>;
}

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: "#070B12" },
  bg: { opacity: 0.95 },
  scrim: { ...({ position: "absolute", left: 0, right: 0, top: 0, bottom: 0 } as const), backgroundColor: "rgba(5,8,14,0.42)" },
  top: { paddingHorizontal: 18, paddingTop: 14, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  kicker: { color: "#F8FAFC", fontFamily: font.b, fontSize: 18 },
  card: { alignItems: "center", justifyContent: "center", paddingHorizontal: 20, gap: 8 },
  title: { color: "#FFFFFF", fontFamily: font.b, fontSize: 34, textAlign: "center", letterSpacing: -0.6 },
  sub: { color: "rgba(248,250,252,0.72)", fontFamily: font.r, fontSize: 14, textAlign: "center", paddingHorizontal: 18 },
  dots: { flexDirection: "row", justifyContent: "center", gap: 7, marginVertical: 8 },
  dot: { width: 7, height: 7, borderRadius: 4, backgroundColor: "rgba(255,255,255,0.28)" },
  dotOn: { backgroundColor: "#F5B841", width: 16 },
  toast: { color: "#FF8A80", fontFamily: font.sb, fontSize: 13, textAlign: "center", paddingHorizontal: 16, marginBottom: 6 },
  actions: { paddingHorizontal: 20, paddingBottom: 10, gap: 8 },
  help: { alignSelf: "center", minHeight: 36, paddingHorizontal: 16, borderRadius: 18, borderWidth: 1, borderColor: "rgba(255,255,255,0.28)", justifyContent: "center" },
  helpText: { color: "#F8FAFC", fontFamily: font.sb, fontSize: 13 },
  connect: { minHeight: 52, borderRadius: 26, backgroundColor: "#F5B841", flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 8 },
  connectText: { color: "#1a1208", fontFamily: font.b, fontSize: 17 },
  helpScrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.5)", justifyContent: "center", padding: 24 },
  helpCard: { backgroundColor: phone.surface, borderRadius: 16, padding: 16, gap: 8 },
  helpTitle: { color: phone.ink, fontFamily: font.b, fontSize: 18 },
  helpBody: { color: phone.muted, fontFamily: font.r, fontSize: 14 },
  helpClose: { alignSelf: "flex-end", minHeight: 44, justifyContent: "center" },
}));
