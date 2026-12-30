// Fullscreen Live view: tap the preview -> black screen. Pinch 1x-8x (8x of the fitted width is past 1:1 sensor
// pixels; past the preview's own resolution the full-resolution master is fetched), pan, double-tap fit <-> 2x,
// swipe down or X to close. New subs swap the image underneath without resetting the zoom.
// Gesture maths is in zoom.ts (unit-tested); this file only wires it to the screen. Minimal UI on purpose.
import { useEffect, useMemo, useRef, useState } from "react";
import { Animated, Image, Modal, PanResponder, PixelRatio, Pressable, Text, useWindowDimensions, View, type GestureResponderEvent } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors, font } from "./theme";
import { CanvasTintToggle, useNightMode } from "./NightMode";
import { Icon } from "./v5/ui";
import { StatusBar } from "expo-status-bar";
import { clampPan, doubleTap, fitSize, pinch, shouldClose, shouldLoadFull, wantsFullRes, zoomLabel, viewportRect, type View2D } from "./zoom";
import { ProgressiveTileLayer } from "./ProgressiveTileLayer";
import { shouldLoadTiles, type TileMeta } from "./progressiveTiles";
import { useProgressivePreview } from "./useProgressivePreview";
import { LiveAnnotationsOverlay, LiveAnnotationsToggle, useLiveLabels } from "./LiveAnnotationsOverlay";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

type Props = { visible: boolean; onClose: () => void; uri: string | null; fullUri: string | null; title: string; subs: number; fullCurrent?: boolean; tileMeta?: TileMeta | null; server?: string; stackId?: string | null };

const PREVIEW_PX = 1200; // LIVE_PREVIEW_EDGE on the server

export function FullscreenLive({ visible, onClose, uri, fullUri, title, subs, fullCurrent = true, tileMeta = null, server = "", stackId = null }: Props) {
  const win = useWindowDimensions();
  const [aspect, setAspect] = useState(1.5);
  const [view, setView] = useState<View2D>({ scale: 1, x: 0, y: 0 });
  const [shown, setShown] = useState<string | null>(uri);
  const [fullShown, setFullShown] = useState<string | null>(null);
  const ins = useSafeAreaInsets();
  const { night, inspectColor, canvasTinted } = useNightMode();
  const [showLabels, toggleLabels] = useLiveLabels(false);
  const drag = useRef(new Animated.Value(0)).current; // swipe-down offset at fit
  const fit = fitSize(win.width, win.height, aspect);
  const ref = useRef({ view, fit, win });
  ref.current = { view, fit, win };

  useEffect(() => { if (uri) Image.getSize(uri, (w, h) => h && setAspect(w / h), () => {}); }, [uri]);
  useEffect(() => { if (!visible) { setView({ scale: 1, x: 0, y: 0 }); drag.setValue(0); } }, [visible]);

  const g = useRef({ start: view, d0: 0, lastTap: 0, moved: false, touches: 0 });
  const responder = useMemo(() => PanResponder.create({
    onStartShouldSetPanResponder: () => true,
    onMoveShouldSetPanResponder: () => true,
    onPanResponderGrant: (e) => {
      g.current = { ...g.current, start: ref.current.view, d0: 0, moved: false, touches: e.nativeEvent.touches.length };
    },
    onPanResponderMove: (e: GestureResponderEvent, s) => {
      const { view: v, fit: f, win: w } = ref.current;
      const t = e.nativeEvent.touches;
      if (t.length >= 2) {
        const d = Math.hypot(t[0].pageX - t[1].pageX, t[0].pageY - t[1].pageY);
        if (!g.current.d0 || g.current.touches < 2) { g.current.d0 = d; g.current.start = v; g.current.touches = 2; }
        const cx = (t[0].pageX + t[1].pageX) / 2 - w.width / 2, cy = (t[0].pageY + t[1].pageY) / 2 - w.height / 2;
        setView(clampPan(pinch(g.current.start, g.current.d0, d, cx, cy), w.width, w.height, f.w, f.h));
        g.current.moved = true;
        return;
      }
      if (Math.abs(s.dx) + Math.abs(s.dy) > 6) g.current.moved = true;
      if (g.current.touches >= 2) return; // finger lifted after a pinch: don't jump
      if (g.current.start.scale > 1.01) {
        const st = g.current.start;
        setView(clampPan({ scale: st.scale, x: st.x + s.dx, y: st.y + s.dy }, w.width, w.height, f.w, f.h));
      } else if (s.dy > 0) drag.setValue(s.dy);
    },
    onPanResponderRelease: (e, s) => {
      const { view: v, win: w } = ref.current;
      if (!g.current.moved) {
        const now = Date.now();
        if (now - g.current.lastTap < 300) {
          setView(clampPan(doubleTap(v, e.nativeEvent.pageX - w.width / 2, e.nativeEvent.pageY - w.height / 2), w.width, w.height, ref.current.fit.w, ref.current.fit.h));
          g.current.lastTap = 0;
        } else g.current.lastTap = now;
        return;
      }
      if (shouldClose(v, s.dx, s.dy, s.vy)) { onClose(); return; }
      Animated.spring(drag, { toValue: 0, useNativeDriver: true }).start();
    },
  }), []);

  const img = (u: string, onLoad?: () => void, hidden?: boolean) => (
    <Image key={u} source={{ uri: u }} onLoad={onLoad} resizeMode="contain"
      style={{ position: "absolute", width: fit.w, height: fit.h, opacity: hidden ? 0 : 1 }} />
  );
  // QA P3(a): only while zoomed (> 1.5x) past the preview's pixels, never latched.
  const wantTiles = shouldLoadTiles(view.scale) && !!tileMeta?.url_template;
  const fullSrc = !wantTiles && shouldLoadFull(view.scale, fit.w, PREVIEW_PX, PixelRatio.get()) && fullUri && fullCurrent ? fullUri : null;
  const progressive = useProgressivePreview({
    stack: { tiles: tileMeta, progressive_preview_url: uri, preview_url: uri },
    server,
    scale: view.scale,
    viewport: viewportRect(view, win.width, win.height, fit.w, fit.h),
    fitW: fit.w,
    pixelRatio: PixelRatio.get(),
  });
  return (
    <Modal visible={visible} animationType="fade" onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
      <View style={{ flex: 1, backgroundColor: "#000000", zIndex: night && inspectColor ? 2147483646 : undefined }} {...responder.panHandlers} testID="fullscreen-live">
        <StatusBar style="light" />
        <View style={{ position: "absolute", top: ins.top + 8, right: 12, zIndex: 4, flexDirection: "row", gap: 8, alignItems: "center" }}>
          <LiveAnnotationsToggle enabled={showLabels} onToggle={toggleLabels} night={night} compact />
          <CanvasTintToggle />
        </View>
        <Animated.View style={{ position: "absolute", left: (win.width - fit.w) / 2, top: (win.height - fit.h) / 2, width: fit.w, height: fit.h,
          transform: [{ translateX: view.x }, { translateY: Animated.add(drag, view.y) as any }, { scale: view.scale }] }}>
          {shown ? img(shown) : null}
          {uri && uri !== shown ? img(uri, () => setShown(uri), true) : null}
          {fullShown && fullCurrent ? img(fullShown) : null}
          {fullSrc && fullSrc !== fullShown ? img(fullSrc, () => setFullShown(fullSrc), true) : null}
          {wantTiles ? (
            <ProgressiveTileLayer meta={progressive.meta} wanted={progressive.wanted} tiles={progressive.tiles}
              revision={progressive.revision} width={fit.w} height={fit.h} />
          ) : null}
          <LiveAnnotationsOverlay stackId={stackId} enabled={showLabels} night={night} width={fit.w} height={fit.h} />
        </Animated.View>
        {canvasTinted ? <View pointerEvents="none" style={{ position: "absolute", top: 0, right: 0, bottom: 0, left: 0, backgroundColor: "#FF0000", mixBlendMode: "multiply", zIndex: 2 }} testID="live-canvas-tint" /> : null}
        <Pressable onPress={onClose} style={{ position: "absolute", top: ins.top + 4, left: Math.max(12, ins.left), width: 48, height: 48, borderRadius: 24, backgroundColor: colors.hud, borderWidth: 1, borderColor: colors.hair, alignItems: "center", justifyContent: "center" }}
          accessibilityRole="button" accessibilityLabel="Close fullscreen" testID="fullscreen-close" hitSlop={8}>
          <Icon name="x" size={22} color={colors.ink} />
        </Pressable>
        <View pointerEvents="none" style={{ position: "absolute", top: ins.top + 10, left: 72 + ins.left, right: 72 + ins.right, alignItems: "center" }}>
          <Text style={{ color: colors.ink, fontFamily: font.b, fontSize: 15 }} numberOfLines={1} testID="fullscreen-title">{title}</Text>
          <Text style={{ color: colors.ink2, fontSize: 12, fontFamily: font.m }}>{subs} {subs === 1 ? "sub" : "subs"}</Text>
        </View>
        <View pointerEvents="none" style={{ position: "absolute", bottom: ins.bottom + 20, left: 0, right: 0, alignItems: "center" }}>
          <Text style={{ color: colors.ink, fontSize: 12, fontFamily: font.sb, backgroundColor: colors.hud, borderRadius: 14, overflow: "hidden", paddingHorizontal: 12, paddingVertical: 6 }} testID="fullscreen-zoom">{zoomLabel(view.scale)}{fullShown && fullCurrent && wantsFullRes(view.scale, fit.w, PREVIEW_PX, PixelRatio.get()) ? " · full res" : ""}</Text>
        </View>
      </View>
    </Modal>
  );
}
