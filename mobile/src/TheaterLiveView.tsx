// Full-bleed Theater Live View. The stack fills the viewport (contain, aspect preserved)
// with pinch / wheel zoom and pan. HUD chrome uses --sp-theater-* tokens so a later
// visual pass can restyle without touching gesture or fade plumbing.
import { useContext, useEffect, useMemo, useRef, useState } from "react";
import {
  Animated, Image, Modal, PanResponder, Platform, Pressable, Text, View,
  useWindowDimensions, type GestureResponderEvent,
} from "react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";
import { useNightMode } from "./NightMode";
import { theaterToken } from "./theaterMode";
import { clampPan, doubleTap, fitSize, pinch, wheelZoom, zoomLabel, type View2D } from "./zoom";
import { LiveCompareLayer } from "./LiveCompareLayer";
import type { CompareStack } from "./liveCompare";
import { StatusBar } from "expo-status-bar";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

function webClass(name: string): object {
  return Platform.OS === "web" ? ({ className: name } as object) : {};
}

export type TheaterRig = { name: string; status?: string; health?: string };
export type TheaterChatLine = { id: number | string; name: string; body: string };

export type TheaterLiveViewProps = {
  visible: boolean;
  onClose: () => void;
  uri: string | null;
  title: string;
  live?: boolean;
  subs?: number;
  integration?: string;
  hudVisible: boolean;
  hudPinned: boolean;
  onActivity?: () => void;
  onTogglePin?: () => void;
  calibration?: string | null;
  rigs?: TheaterRig[];
  chat?: TheaterChatLine[];
  stack?: CompareStack | null;
};

export function TheaterLiveView({
  visible, onClose, uri, title, live = false, subs = 0, integration = "—",
  hudVisible, hudPinned, onActivity, onTogglePin,
  calibration = null, rigs = [], chat = [], stack = null,
}: TheaterLiveViewProps) {
  const win = useWindowDimensions();
  const ins = useContext(SafeAreaInsetsContext) ?? { top: 0, right: 0, bottom: 0, left: 0 };
  const { night, inspectColor, canvasTinted } = useNightMode();
  const [compareOn, setCompareOn] = useState(false);
  useEffect(() => { if (!visible) setCompareOn(false); }, [visible]);
  const [aspect, setAspect] = useState(1.5);
  const [view, setView] = useState<View2D>({ scale: 1, x: 0, y: 0 });
  const [inspOpen, setInspOpen] = useState(false);
  const [inspSeg, setInspSeg] = useState<"cal" | "rigs" | "chat">("rigs");
  const narrow = win.width < 800;
  const font = "-apple-system, BlinkMacSystemFont, \"SF Pro Display\", \"SF Pro Text\", Inter, system-ui, sans-serif";
  const fit = fitSize(win.width, win.height, aspect);
  const ref = useRef({ view, fit, win });
  ref.current = { view, fit, win };
  const stageRef = useRef<View | null>(null);

  const bg = theaterToken("--sp-theater-bg", night);
  const hudBg = theaterToken("--sp-theater-hud-bg", night);
  const ink = theaterToken("--sp-theater-hud-ink", night);
  const muted = theaterToken("--sp-theater-hud-muted", night);
  const line = theaterToken("--sp-theater-hud-line", night);
  const liveColor = theaterToken("--sp-theater-live", night);
  const liveInk = theaterToken("--sp-theater-live-ink", night);
  const fadeMs = theaterToken("--sp-theater-fade-ms", night);
  const hudOpacity = useRef(new Animated.Value(1)).current;
  useEffect(() => {
    Animated.timing(hudOpacity, { toValue: hudVisible ? 1 : 0, duration: 280, useNativeDriver: true }).start();
  }, [hudVisible, hudOpacity]);

  useEffect(() => {
    if (uri) Image.getSize(uri, (w, h) => h && setAspect(w / h), () => {});
  }, [uri]);
  useEffect(() => {
    if (!visible) setView({ scale: 1, x: 0, y: 0 });
  }, [visible]);

  const g = useRef({ start: view, d0: 0, lastTap: 0, moved: false, touches: 0 });
  const responder = useMemo(() => PanResponder.create({
    onStartShouldSetPanResponder: () => true,
    onMoveShouldSetPanResponder: () => true,
    onPanResponderGrant: (e) => {
      onActivity?.();
      g.current = { ...g.current, start: ref.current.view, d0: 0, moved: false, touches: e.nativeEvent.touches.length };
    },
    onPanResponderMove: (e: GestureResponderEvent, s) => {
      onActivity?.();
      const { view: v, fit: f, win: w } = ref.current;
      const t = e.nativeEvent.touches;
      if (t.length >= 2) {
        const d = Math.hypot(t[0].pageX - t[1].pageX, t[0].pageY - t[1].pageY);
        if (!g.current.d0 || g.current.touches < 2) { g.current.d0 = d; g.current.start = v; g.current.touches = 2; }
        const cx = (t[0].pageX + t[1].pageX) / 2 - w.width / 2;
        const cy = (t[0].pageY + t[1].pageY) / 2 - w.height / 2;
        setView(clampPan(pinch(g.current.start, g.current.d0, d, cx, cy), w.width, w.height, f.w, f.h));
        g.current.moved = true;
        return;
      }
      if (Math.abs(s.dx) + Math.abs(s.dy) > 6) g.current.moved = true;
      if (g.current.touches >= 2) return;
      if (g.current.start.scale > 1.01) {
        const st = g.current.start;
        setView(clampPan({ scale: st.scale, x: st.x + s.dx, y: st.y + s.dy }, w.width, w.height, f.w, f.h));
      }
    },
    onPanResponderRelease: (e) => {
      const { view: v, win: w } = ref.current;
      if (!g.current.moved) {
        const now = Date.now();
        if (now - g.current.lastTap < 300) {
          setView(clampPan(doubleTap(v, e.nativeEvent.pageX - w.width / 2, e.nativeEvent.pageY - w.height / 2), w.width, w.height, ref.current.fit.w, ref.current.fit.h));
          g.current.lastTap = 0;
        } else {
          g.current.lastTap = now;
          onActivity?.();
        }
      }
    },
  }), [onActivity]);

  useEffect(() => {
    if (Platform.OS !== "web" || !visible) return undefined;
    const node: { addEventListener?: Function; removeEventListener?: Function; getBoundingClientRect?: () => DOMRect } | null =
      (stageRef.current as unknown as { addEventListener?: Function }) ?? null;
    const host = (globalThis as { document?: Document }).document?.querySelector?.("[data-testid=theater-live]") as HTMLElement | null;
    const el = (node?.addEventListener ? node : host) as HTMLElement | null;
    if (!el?.addEventListener) return undefined;
    const onWheel = (ev: WheelEvent) => {
      ev.preventDefault();
      onActivity?.();
      const rect = el.getBoundingClientRect();
      const { view: v, fit: f, win: w } = ref.current;
      const cx = ev.clientX - rect.left - w.width / 2;
      const cy = ev.clientY - rect.top - w.height / 2;
      setView(clampPan(wheelZoom(v, ev.deltaY * (ev.ctrlKey ? 4 : 1), cx, cy), w.width, w.height, f.w, f.h));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [visible, onActivity]);

  const hudFade = Platform.OS === "web"
    ? { opacity: hudVisible ? 1 : 0, transitionProperty: "opacity", transitionDuration: fadeMs }
    : { opacity: hudOpacity };

  return (
    <Modal visible={visible} animationType="fade" onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
      <View
        ref={stageRef as never}
        style={{ flex: 1, backgroundColor: bg, zIndex: night && inspectColor ? 2147483646 : undefined }}
        {...(compareOn ? {} : responder.panHandlers)}
        testID="theater-live"
        accessibilityLabel="Theater live view"
      >
        <StatusBar style="light" />
        <View
          pointerEvents="none"
          style={{
            position: "absolute",
            left: (win.width - fit.w) / 2,
            top: (win.height - fit.h) / 2,
            width: fit.w,
            height: fit.h,
            transform: [{ translateX: view.x }, { translateY: view.y }, { scale: view.scale }],
          }}
        >
          {uri ? (
            <Image
              source={{ uri }}
              resizeMode="contain"
              style={{ width: fit.w, height: fit.h }}
              testID="theater-live-image"
            />
          ) : (
            <View style={{ flex: 1, alignItems: "center", justifyContent: "center" }}>
              <Text style={{ color: muted, fontSize: 15 }} testID="theater-empty">Waiting for the first preview.</Text>
            </View>
          )}
        </View>
        {canvasTinted ? (
          <View pointerEvents="none" style={{ position: "absolute", top: 0, right: 0, bottom: 0, left: 0, backgroundColor: "#FF0000", mixBlendMode: "multiply", zIndex: 2 }} testID="theater-canvas-tint" />
        ) : null}

        <Animated.View
          pointerEvents={hudVisible ? "box-none" : "none"}
          style={[{ position: "absolute", top: ins.top + 12, left: 12, right: 12, alignItems: "center", zIndex: 40 }, hudFade]}
          testID="theater-hud-top"
        >
          <View
            {...webClass("hud")}
            style={{
              height: 40, borderRadius: 12, paddingHorizontal: 10, flexDirection: "row", flexWrap: "nowrap", alignItems: "center", gap: 8,
              backgroundColor: hudBg, maxWidth: "100%", overflow: "hidden",
              ...(Platform.OS === "web" ? { backdropFilter: "blur(30px) saturate(170%)", boxShadow: "inset 0 0 0 1px rgba(255,255,255,.09), 0 8px 30px rgba(0,0,0,.28)" } as object : { borderWidth: 1, borderColor: line }),
            }}
          >
            {live ? (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexShrink: 0 }} testID="theater-live-badge">
                <View style={{ width: 7, height: 7, borderRadius: 99, backgroundColor: liveColor, ...(Platform.OS === "web" ? { boxShadow: `0 0 8px ${liveColor}` } as object : null) }} />
                <Text style={{ color: liveInk, fontSize: 11, fontWeight: "700", letterSpacing: 0.6, fontFamily: font }}>LIVE</Text>
              </View>
            ) : null}
            <Text style={{ color: ink, fontSize: 13, fontWeight: "600", maxWidth: narrow ? 118 : 220, flexShrink: 1, fontFamily: font }} numberOfLines={1} testID="theater-title">{title}</Text>
            {narrow ? null : <Text style={{ color: muted, fontSize: 12, fontVariant: ["tabular-nums"], fontFamily: font }} testID="theater-subs">{subs} {subs === 1 ? "sub" : "subs"}</Text>}
            {narrow ? null : <Text style={{ color: muted, fontSize: 12, fontVariant: ["tabular-nums"], fontFamily: font }} testID="theater-integration">{integration}</Text>}
            <Pressable onPress={() => setInspOpen((open) => !open)} style={{ width: 28, height: 28, alignItems: "center", justifyContent: "center" }} accessibilityRole="button" accessibilityLabel={inspOpen ? "Hide inspector" : "Show inspector"} testID="theater-insp-toggle">
              <Text style={{ color: ink, fontSize: 14 }}>☰</Text>
            </Pressable>
            <Pressable onPress={onTogglePin} style={{ width: 28, height: 28, alignItems: "center", justifyContent: "center" }} accessibilityRole="button" accessibilityLabel={hudPinned ? "Unpin HUD" : "Pin HUD"} testID="theater-hud-pin">
              <View style={{ width: 16, height: 16, alignItems: "center" }}>
                <View style={{ width: 8, height: 8, borderRadius: 8, borderWidth: 1.5, borderColor: ink, backgroundColor: hudPinned ? ink : "transparent" }} />
                <View style={{ width: 1.5, height: 6, backgroundColor: ink, marginTop: -1 }} />
              </View>
            </Pressable>
            <Pressable onPress={onClose} style={{ width: 28, height: 28, alignItems: "center", justifyContent: "center" }} accessibilityRole="button" accessibilityLabel="Exit Theater Mode" testID="theater-exit">
              <Text style={{ color: ink, fontSize: 16, fontWeight: "700" }}>×</Text>
            </Pressable>
          </View>
        </Animated.View>

        <Animated.View
          pointerEvents={hudVisible ? "box-none" : "none"}
          style={[{ position: "absolute", left: 0, right: inspOpen && !narrow ? 300 : 0, bottom: inspOpen && narrow ? "46%" : ins.bottom + 16, alignItems: "center", zIndex: 40 }, hudFade]}
          testID="theater-hud-bottom"
        >
          <View
            {...webClass("micro")}
            style={{
              height: 44, borderRadius: 22, paddingHorizontal: 12, flexDirection: "row", alignItems: "center", gap: 10,
              backgroundColor: hudBg,
              ...(Platform.OS === "web" ? { backdropFilter: "blur(30px) saturate(170%)", boxShadow: "inset 0 0 0 1px rgba(255,255,255,.09), 0 8px 30px rgba(0,0,0,.28)" } as object : { borderWidth: 1, borderColor: line }),
            }}
            testID="theater-telemetry"
          >
            <Text style={{ color: muted, fontSize: 12, fontFamily: font }} testID="theater-zoom">{zoomLabel(view.scale)}</Text>
            <Pressable onPress={() => setView({ scale: 1, x: 0, y: 0 })} accessibilityRole="button" accessibilityLabel="Reset zoom" testID="theater-zoom-reset" style={{ height: 26, borderRadius: 13, paddingHorizontal: 10, justifyContent: "center", backgroundColor: "rgba(255,255,255,0.08)" }}>
              <Text style={{ color: ink, fontSize: 12, fontWeight: "600", fontFamily: font }}>Fit</Text>
            </Pressable>
            <Pressable onPress={onTogglePin} accessibilityRole="button" accessibilityLabel={hudPinned ? "Unpin HUD" : "Pin HUD"} style={{ height: 26, borderRadius: 13, paddingHorizontal: 10, justifyContent: "center", backgroundColor: "rgba(255,255,255,0.08)" }}>
              <Text style={{ color: ink, fontSize: 12, fontWeight: "600", fontFamily: font }}>{hudPinned ? "Pinned" : "Pin"}</Text>
            </Pressable>
          </View>
        </Animated.View>

        {visible ? <LiveCompareLayer owner="theater" stack={stack} server="" width={win.width} height={win.height} onEnabledChange={setCompareOn} /> : null}

        {inspOpen ? (
          <View
            testID="theater-inspector"
            {...webClass("insp")}
            style={narrow
              ? { position: "absolute", left: 0, right: 0, bottom: 0, height: "42%", maxHeight: "42%", borderTopLeftRadius: 16, borderTopRightRadius: 16, backgroundColor: night ? "rgba(20,0,0,0.82)" : "rgba(20,22,28,0.72)", borderTopWidth: 1, borderTopColor: line, padding: 10, ...(Platform.OS === "web" ? { backdropFilter: "blur(36px) saturate(160%)" } as object : null) }
              : { position: "absolute", top: 0, right: 0, bottom: 0, width: 300, backgroundColor: night ? "rgba(20,0,0,0.82)" : "rgba(20,22,28,0.72)", borderLeftWidth: 1, borderLeftColor: line, padding: 10 }}
          >
            <View style={{ flexDirection: "row", height: 26, borderRadius: 8, backgroundColor: "rgba(255,255,255,0.06)", padding: 2, marginBottom: 8 }}>
              {(["rigs", "cal", "chat"] as const).map((item) => (
                <Pressable key={item} onPress={() => setInspSeg(item)} style={{ flex: 1, alignItems: "center", justifyContent: "center", borderRadius: 6, backgroundColor: inspSeg === item ? "rgba(255,255,255,0.12)" : "transparent" }}>
                  <Text style={{ color: ink, fontSize: 12, fontFamily: font }}>{item === "cal" ? "Calibration" : item === "rigs" ? "Rigs" : "Chat"}</Text>
                </Pressable>
              ))}
            </View>
            {inspSeg === "cal" ? <Text style={{ color: muted, fontSize: 12, fontFamily: font }}>{calibration || "Calibration stays with the party host."}</Text> : null}
            {inspSeg === "rigs" ? (rigs.length ? rigs.map((rig) => (
              <View key={rig.name} style={{ flexDirection: "row", alignItems: "center", gap: 8, minHeight: 28, borderBottomWidth: 1, borderBottomColor: "rgba(255,255,255,0.07)" }}>
                <View style={{ width: 7, height: 7, borderRadius: 99, backgroundColor: rig.status === "uploading" ? "#62D6BE" : rig.health === "slow" || rig.status === "idle" ? "#F2A65E" : "#30D158" }} />
                <Text style={{ color: ink, fontSize: 12, fontFamily: font }}>{rig.name}</Text>
              </View>
            )) : <Text style={{ color: muted, fontSize: 12 }}>Waiting for the first sub.</Text>) : null}
            {inspSeg === "chat" ? (chat.length ? chat.map((line) => (
              <Text key={String(line.id)} style={{ color: ink, fontSize: 12, marginBottom: 6, fontFamily: font }}><Text style={{ fontWeight: "700" }}>{line.name} </Text>{line.body}</Text>
            )) : <Text style={{ color: muted, fontSize: 12 }}>No chat yet.</Text>) : null}
          </View>
        ) : null}
      </View>
    </Modal>
  );
}

export function TheaterTrigger({ onPress, compact = false }: { onPress: () => void; compact?: boolean }) {
  const { night } = useNightMode();
  const ink = theaterToken("--sp-theater-hud-ink", night);
  const hudBg = theaterToken("--sp-theater-hud-bg", night);
  const line = theaterToken("--sp-theater-hud-line", night);
  return (
    <Pressable
      onPress={onPress}
      style={{
        minHeight: compact ? 32 : 44,
        minWidth: compact ? 32 : 44,
        paddingHorizontal: compact ? 10 : 14,
        borderRadius: 14,
        borderWidth: 1,
        borderColor: line,
        backgroundColor: hudBg,
        alignItems: "center",
        justifyContent: "center",
        zIndex: 1,
      }}
      accessibilityRole="button"
      accessibilityLabel="Enter Theater Mode"
      testID="live-open-theater"
    >
      <Text style={{ color: ink, fontSize: compact ? 12 : 14, fontWeight: "600" }}>Theater</Text>
    </Pressable>
  );
}
