import { useRouter } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, Text, View, useWindowDimensions } from "react-native";
import { asiair, useAsiair } from "../src/asiair/rn/controller";
import { CONNECT_DEVICES, deviceIndex, readLastDevice, writeLastDevice } from "../src/connectDevices";
import { DeviceArt } from "../src/DeviceArt";
import { lockLandscape, lockPortrait } from "../src/landscapeLock";
import { listMyParties } from "../src/parties";
import { AppearanceToggle, useAppearance } from "../src/Appearance";
import { phone } from "../src/phoneTokens";
import { font } from "../src/theme";
import { themedSheet } from "../src/themedStyles";
import { TabErrorBoundary } from "../src/TabErrorBoundary";

function ConnectScreen() {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const { resolved } = useAppearance();
  const asiairState = useAsiair();
  const start = deviceIndex(readLastDevice());
  const [index, setIndex] = useState(start);
  const [toast, setToast] = useState("");
  const device = CONNECT_DEVICES[index] || CONNECT_DEVICES[0];
  const [busy, setBusy] = useState(false);
  const connecting = busy || asiairState.phase === "discovering";
  const pageW = Math.max(280, width);

  useEffect(() => { void lockPortrait(); }, []);

  const dots = useMemo(() => CONNECT_DEVICES.map((item, i) => i === index), [index]);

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
    } catch { /* fall through to parties */ }
    router.replace("/party");
  }

  return (
    <View style={styles.screen} testID="connect-screen">
      <View style={styles.top}>
        <Text style={styles.kicker}>Connect to…</Text>
        <AppearanceToggle compact />
      </View>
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
            <DeviceArt kind={item.art} light={resolved === "light"} />
            <Text style={styles.title}>{item.name}</Text>
            <Text style={styles.sub}>{item.subtitle}</Text>
          </View>
        ))}
      </ScrollView>
      <View style={styles.dots} testID="connect-dots">
        {dots.map((on, i) => <View key={CONNECT_DEVICES[i].id} style={[styles.dot, on && styles.dotOn]} />)}
      </View>
      {toast ? <Text style={styles.toast} testID="connect-toast">{toast}</Text> : null}
      <Pressable
        style={styles.connect}
        onPress={() => { void connect(); }}
        disabled={connecting}
        accessibilityRole="button"
        accessibilityLabel={connecting ? "Connecting" : `Connect ${device.name}`}
        testID="connect-button"
      >
        {connecting ? <ActivityIndicator color={phone.amberInk} /> : null}
        <Text style={styles.connectText}>{connecting ? "Connecting…" : "Connect"}</Text>
      </Pressable>
    </View>
  );
}

export default function ConnectRoute() {
  return <TabErrorBoundary name="Connect"><ConnectScreen /></TabErrorBoundary>;
}

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: phone.canvas, paddingTop: 12, paddingBottom: 12 },
  top: { paddingHorizontal: 16, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  kicker: { color: phone.ink, fontFamily: font.b, fontSize: 22 },
  card: { alignItems: "center", justifyContent: "center", paddingHorizontal: 24, gap: 10 },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 28, textAlign: "center" },
  sub: { color: phone.muted, fontFamily: font.r, fontSize: 14, textAlign: "center" },
  dots: { flexDirection: "row", justifyContent: "center", gap: 6, marginVertical: 10 },
  dot: { width: 7, height: 7, borderRadius: 4, backgroundColor: phone.line },
  dotOn: { backgroundColor: phone.teal },
  toast: { color: phone.live, fontFamily: font.sb, fontSize: 13, textAlign: "center", paddingHorizontal: 16, marginBottom: 8 },
  connect: { marginHorizontal: 20, minHeight: 48, borderRadius: 24, backgroundColor: phone.amber, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 8 },
  connectText: { color: phone.amberInk, fontFamily: font.b, fontSize: 16 },
}));
