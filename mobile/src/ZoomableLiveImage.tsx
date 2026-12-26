// v5 Livestream stage (GDL_HANDOFF_SPEC A3): the live stack fills the stage (cover), with UI-thread gestures
// (react-native-gesture-handler 3.5 + Reanimated 4.7, both already compiled into the IPA: zero new pods).
//  - pinch 1-8x about the fingers with rubber-band past both ends, spring back on release
//  - pan only while zoomed, rubber-band at the edges, momentum (withDecay) on release
//  - double-tap 1x <-> 2.5x about the tap point; single tap toggles the chrome
//  - Reset pill + corner mini-map past 1.05x; the full-res master only while really zoomed (QA P3a)
//  - web: mouse wheel / trackpad zoom about the cursor, drag to pan, double-click, Reset button
// No React render per gesture frame: the transform is driven by shared values; JS only hears threshold crossings.
import { useCallback, useEffect, useRef, useState } from "react";
import { stackIdentity } from "./partySync";
import { Image, PixelRatio, Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { Gesture, GestureDetector } from "react-native-gesture-handler";
import Animated, {
  runOnJS,
  useAnimatedReaction,
  useAnimatedStyle,
  useSharedValue,
  withDecay,
  withSpring,
  withTiming,
  type SharedValue,
} from "react-native-reanimated";
import { FullscreenLive } from "./FullscreenLive";
import { ProgressiveTileLayer } from "./ProgressiveTileLayer";
import { livePreviewUri } from "./progressiveTiles";
import { useProgressivePreview } from "./useProgressivePreview";
import { LiveAnnotationsOverlay, LiveAnnotationsToggle, useLiveLabels } from "./LiveAnnotationsOverlay";
import { stackIdFrom } from "./liveAnnotations";
import { LiveImagePinsOverlay } from "./LiveImagePinsOverlay";
import { activityLines } from "./asiair/job";
import { useAsiair } from "./asiair/rn/controller";
import { diag } from "./diag";
import { colors, font, motion, SPRING } from "./theme";
import { CanvasTintToggle, useNightMode } from "./NightMode";
import { Icon } from "./v5/ui";
import {
  clampPan, clampScale, coverSize, doubleTap, fitSize, fullIsCurrent, MAX_ZOOM, MIN_ZOOM, panBounds, rubber, shouldLoadFull,
  viewportRect, wheelZoom, zoomLabel,
} from "./zoom";
import { shouldLoadTiles } from "./progressiveTiles";

const PREVIEW_PX = 1200;
const MINI_H = 52;

type Props = {
  stack: any;
  server: string;
  partyId: string;
  width: number;
  height: number;
  title?: string;
  /** Shared zoom scale (the parent fades its top bar from it without re-rendering). */
  scale?: SharedValue<number>;
  hudPadL?: number;
  hudBottom?: number;
  isLandscape?: boolean;
  chatCollapsed?: boolean;
  onToggleChat?: () => void;
  onToggleChrome?: () => void;
  onZoomedChange?: (zoomed: boolean) => void;
  /** Empty stage: primary action (Collect images from rig / Join). */
  emptyAction?: { label: string; onPress: () => void; testID?: string } | null;
  statusLine?: string | null;
  hideVersion?: boolean;
  fit?: boolean;
  onFrameAspect?: (aspect: number) => void;
  /** Pixels to keep clear under a floating top bar. */
  topInset?: number;
  pinRole?: string | null;
  pinsEnabled?: boolean;
  pinsClosed?: boolean;
  canModeratePins?: boolean;
};

export function ZoomableLiveImage({
  stack, server, partyId, width, height, title = "", scale, hudPadL = 12, hudBottom = 12, isLandscape = false,
  chatCollapsed = false, onToggleChat, onToggleChrome, onZoomedChange, emptyAction, statusLine, hideVersion = false, fit = false, onFrameAspect, topInset = 0,
  pinRole = null, pinsEnabled = false, pinsClosed = false, canModeratePins = false,
}: Props) {
  const s = useAsiair();
  const { night, inspectColor, canvasTinted } = useNightMode();
  const [showLabels, toggleLabels] = useLiveLabels(false);
  const annotationStackId = stackIdFrom(stack);
  const uri = livePreviewUri(stack, server);
  const fullUri = stack?.full_url ? server + stack.full_url : null;
  const fullCurrent = fullIsCurrent(stack?.full_subs, stack?.preview_subs);

  const [aspect, setAspect] = useState(1.5);
  const [shown, setShown] = useState<string | null>(null);
  const [fullShown, setFullShown] = useState<string | null>(null);
  // QA B4: a cleared stack or a different stack (target change) drops the image on screen now; only a newer
  // render of the SAME stack cross-fades over the old one.
  const identity = stackIdentity(stack);
  useEffect(() => {
    setShown(null);
    setFullShown(null);
  }, [identity]);
  useEffect(() => {
    setCommittedView({ scale: 1, x: 0, y: 0 });
  }, [identity]);
  useEffect(() => {
    if (!uri) { setShown(null); setFullShown(null); }
  }, [uri]);
  const [committed, setCommitted] = useState(1); // scale as of the last gesture end (labels, full-res)
  const [committedView, setCommittedView] = useState({ scale: 1, x: 0, y: 0 });
  const [fullscreen, setFullscreen] = useState(false);
  const [pinView, setPinView] = useState({ scale: 1, x: 0, y: 0 });

  const W = Math.max(1, width);
  const H = Math.max(1, height);
  const inset = fit ? Math.max(0, topInset) : 0;
  const stageH = Math.max(1, H - inset);
  // Phone guests letterbox under the top bar (contain, never wider than the stage).
  const cover = fit ? fitSize(W, stageH, aspect) : coverSize(W, H, aspect);
  const resize = fit ? "contain" as const : "cover" as const;

  const own = useSharedValue(1);
  const sv = scale ?? own;
  const x = useSharedValue(0);
  const y = useSharedValue(0);
  const s0 = useSharedValue(1);
  const x0 = useSharedValue(0);
  const y0 = useSharedValue(0);
  const dims = useSharedValue({ w: W, h: H, cw: cover.w, ch: cover.h });

  useEffect(() => {
    dims.value = { w: W, h: H, cw: cover.w, ch: cover.h };
    // Rotation / resize keeps the zoom; re-clamp the pan with a spring.
    const c = clampPan({ scale: sv.value, x: x.value, y: y.value }, W, H, cover.w, cover.h);
    x.value = withSpring(c.x, SPRING);
    y.value = withSpring(c.y, SPRING);
  }, [W, H, cover.w, cover.h]);

  useEffect(() => {
    if (uri) Image.getSize(uri, (w, h) => {
      if (!h) return;
      const next = w / h;
      setAspect(next);
      onFrameAspect?.(next);
    }, () => {});
  }, [uri, onFrameAspect]);

  const commit = useCallback((v: number) => {
    setCommitted(Math.round(v * 100) / 100);
    setCommittedView({ scale: v, x: x.value, y: y.value });
  }, []);
  const zoomedRef = useRef(false);
  const zoomedChange = useCallback((z: boolean) => {
    if (zoomedRef.current === z) return;
    zoomedRef.current = z;
    onZoomedChange?.(z);
  }, [onZoomedChange]);
  const toggleChrome = useCallback(() => onToggleChrome?.(), [onToggleChrome]);

  // Threshold crossings only (not per frame): swipe-back guard + chrome dim live in the parent.
  useAnimatedReaction(() => sv.value > 1.05, (z, prev) => {
    if (z !== prev) runOnJS(zoomedChange)(z);
  });

  const settle = (ts: number) => {
    "worklet";
    const d = dims.value;
    const c = clampPan({ scale: ts, x: x.value, y: y.value }, d.w, d.h, d.cw, d.ch);
    sv.value = withSpring(ts, SPRING);
    x.value = withSpring(c.x, SPRING);
    y.value = withSpring(c.y, SPRING);
    runOnJS(commit)(ts);
  };

  const pinch = Gesture.Pinch()
    .onStart(() => { s0.value = sv.value; x0.value = x.value; y0.value = y.value; })
    .onUpdate((e) => {
      const d = dims.value;
      const ns = rubber(s0.value * e.scale, MIN_ZOOM, MAX_ZOOM);
      const fx = e.focalX - d.w / 2;
      const fy = e.focalY - d.h / 2;
      const k = ns / s0.value;
      x.value = fx - (fx - x0.value) * k;
      y.value = fy - (fy - y0.value) * k;
      sv.value = ns;
    })
    .onEnd(() => { settle(clampScale(sv.value)); });

  const pan = Gesture.Pan()
    .averageTouches(true)
    .manualActivation(true)
    .onTouchesMove((e, st) => {
      if (sv.value > 1.01 || e.numberOfTouches >= 2) st.activate();
      else st.fail();
    })
    .onStart(() => { x0.value = x.value; y0.value = y.value; })
    .onUpdate((e) => {
      const d = dims.value;
      const b = panBounds(sv.value, d.w, d.h, d.cw, d.ch);
      x.value = rubber(x0.value + e.translationX, -b.x, b.x);
      y.value = rubber(y0.value + e.translationY, -b.y, b.y);
    })
    .onEnd((e) => {
      const d = dims.value;
      const b = panBounds(sv.value, d.w, d.h, d.cw, d.ch);
      x.value = withDecay({ velocity: e.velocityX, clamp: [-b.x, b.x], rubberBandEffect: true });
      y.value = withDecay({ velocity: e.velocityY, clamp: [-b.y, b.y], rubberBandEffect: true });
      runOnJS(commit)(sv.value);
    });
  // The first 24 pt of the left edge always belongs to the iOS swipe-back gesture.
  if (Platform.OS === "ios") pan.hitSlop({ left: -24 });

  const dbl = Gesture.Tap()
    .numberOfTaps(2)
    .maxDelay(250)
    .onEnd((e) => {
      const d = dims.value;
      const t = doubleTap({ scale: sv.value, x: x.value, y: y.value }, e.x - d.w / 2, e.y - d.h / 2);
      const c = clampPan(t, d.w, d.h, d.cw, d.ch);
      sv.value = withTiming(c.scale, { duration: motion.medium });
      x.value = withTiming(c.x, { duration: motion.medium });
      y.value = withTiming(c.y, { duration: motion.medium });
      runOnJS(commit)(c.scale);
    });
  const one = Gesture.Tap().requireExternalGestureToFail(dbl).onEnd(() => { runOnJS(toggleChrome)(); });
  const gesture = Gesture.Simultaneous(pinch, pan, Gesture.Exclusive(dbl, one));

  useAnimatedReaction(
    () => ({ scale: sv.value, x: x.value, y: y.value }),
    (next, prev) => {
      if (!prev || next.scale !== prev.scale || next.x !== prev.x || next.y !== prev.y) runOnJS(setPinView)(next);
    },
  );

  const imageStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: x.value }, { translateY: y.value }, { scale: sv.value }],
  }));
  const zoomedOnly = useAnimatedStyle(() => ({ opacity: withTiming(sv.value > 1.05 ? 1 : 0, { duration: motion.short }) }));
  const fitOnly = useAnimatedStyle(() => ({ opacity: withTiming(sv.value > 1.05 ? 0 : 1, { duration: motion.short }) }));
  const miniW = Math.round(Math.max(MINI_H, Math.min(96, MINI_H * aspect)));
  const rectStyle = useAnimatedStyle(() => {
    const d = dims.value;
    const r = viewportRect({ scale: sv.value, x: x.value, y: y.value }, d.w, d.h, d.cw, d.ch);
    return { left: r.left * miniW, top: r.top * MINI_H, width: r.width * miniW, height: r.height * MINI_H };
  });

  const reset = useCallback(() => {
    sv.value = withTiming(1, { duration: motion.medium });
    x.value = withTiming(0, { duration: motion.medium });
    y.value = withTiming(0, { duration: motion.medium });
    setCommitted(1);
    setCommittedView({ scale: 1, x: 0, y: 0 });
  }, []);

  // Web: mouse wheel / trackpad pinch zooms about the cursor.
  const stageRef = useRef<any>(null);
  useEffect(() => {
    if (Platform.OS !== "web") return;
    const node: any = stageRef.current;
    if (!node?.addEventListener) return;
    let t: any = null;
    const onWheel = (ev: any) => {
      ev.preventDefault();
      const rect = node.getBoundingClientRect();
      const d = dims.value;
      const cx = ev.clientX - rect.left - d.w / 2;
      const cy = ev.clientY - rect.top - d.h / 2;
      const next = clampPan(wheelZoom({ scale: sv.value, x: x.value, y: y.value }, ev.deltaY * (ev.ctrlKey ? 4 : 1), cx, cy), d.w, d.h, d.cw, d.ch);
      sv.value = next.scale;
      x.value = next.x;
      y.value = next.y;
      clearTimeout(t);
      t = setTimeout(() => {
        setCommitted(Math.round(next.scale * 100) / 100);
        setCommittedView({ scale: next.scale, x: next.x, y: next.y });
      }, 120);
    };
    node.addEventListener("wheel", onWheel, { passive: false });
    return () => { node.removeEventListener("wheel", onWheel); clearTimeout(t); };
  }, [shown]);

  const job = s.job && s.job.partyId === String(partyId) ? s.job : null;
  const received = stack?.received_count ?? stack?.accepted_count ?? 0;
  const accepted = stack?.accepted_count ?? 0;

  let empty = "Waiting for the first sub.";
  if (received > 0) empty = `Stacking first subs… (${received} received)`;
  else if (job && s.progress && !s.progress.done) {
    const now = activityLines(s.transfer, s.upload);
    empty = `Your lights go first · ${s.progress.label}${now.length ? `\n${now.join("\n")}` : ""}`;
  } else if (s.watch?.status === "watching" && s.watch.partyId === String(partyId)) {
    empty = "Watching the ASIAIR for the first new sub…";
  }

  // QA P3(a): full.jpg only while zoomed past 1.5x and past the preview's pixels; never latched.
  // Progressive tiles replace the ~18 MB full.jpg when the server advertises tile metadata.
  const wantTiles = shouldLoadTiles(committed) && !!stack?.tiles?.url_template;
  const wantFull = !wantTiles && shouldLoadFull(committed, cover.w, PREVIEW_PX, PixelRatio.get());
  const fullSrc = wantFull && fullUri && fullCurrent ? fullUri : null;
  const tileViewport = viewportRect(committedView, W, H, cover.w, cover.h);
  const progressive = useProgressivePreview({
    stack, server, scale: committed, viewport: tileViewport, fitW: cover.w, pixelRatio: PixelRatio.get(),
  });
  const zoomed = committed > 1.05;
  const version = stack?.preview_version ?? stack?.stack_version;
  const layer = { position: "absolute" as const, width: cover.w, height: cover.h };
  const imageBox = fit ? { width: "100%" as const, height: "100%" as const } : layer;

  return (
    <View ref={stageRef} style={[styles.stage, { width: W, height: H }, night && inspectColor ? { zIndex: 2147483646 } : null]} testID="live-stage-image">
      {shown || uri ? (
        <GestureDetector gesture={gesture}>
          <View style={StyleSheet.absoluteFill} testID="live-gesture-area">
            <Animated.View pointerEvents="none" style={[{ position: "absolute", left: (W - cover.w) / 2, top: inset + (stageH - cover.h) / 2, width: cover.w, height: cover.h }, imageStyle]}>
              {shown ? <Image source={{ uri: shown }} style={imageBox} resizeMode={resize} testID="live-preview" /> : null}
              {canvasTinted && Platform.OS !== "web" ? <View pointerEvents="none" style={[StyleSheet.absoluteFill, { backgroundColor: "#FF0000", mixBlendMode: "multiply" }]} testID="live-canvas-tint" /> : null}
              {uri && uri !== shown ? (
                <Image
                  key={uri}
                  source={{ uri }}
                  style={[imageBox, { opacity: shown ? 0 : 1 }]}
                  resizeMode={resize}
                  onLoad={() => {
                    if (!shown) {
                      diag("first_preview_seen", { jobId: job?.id, partyId: String(partyId), version: Number((uri.match(/[?&]v=(\d+)/) || [])[1]) || null, accepted });
                    }
                    setShown(uri);
                  }}
                />
              ) : null}
              {fullShown && fullCurrent ? <Image source={{ uri: fullShown }} style={layer} resizeMode="cover" /> : null}
              {fullSrc && fullSrc !== fullShown ? (
                <Image key={fullSrc} source={{ uri: fullSrc }} style={[layer, { opacity: 0 }]} resizeMode="cover" onLoad={() => setFullShown(fullSrc)} />
              ) : null}
              {wantTiles ? (
                <ProgressiveTileLayer meta={progressive.meta} wanted={progressive.wanted} tiles={progressive.tiles}
                  revision={progressive.revision} width={cover.w} height={cover.h} />
              ) : null}
              <LiveAnnotationsOverlay stackId={annotationStackId} enabled={showLabels} night={night} width={cover.w} height={cover.h} version={version} />
            </Animated.View>
          </View>
        </GestureDetector>
      ) : (
        <View style={styles.emptyWrap}>
          {statusLine ? null : <Text style={styles.empty} testID="live-empty">{empty}</Text>}
          {emptyAction ? (
            <Pressable onPress={emptyAction.onPress} style={styles.emptyBtn} testID={emptyAction.testID ?? "live-empty-action"} accessibilityRole="button">
              <Text style={styles.emptyBtnText}>{emptyAction.label}</Text>
            </Pressable>
          ) : null}
          {statusLine ? <Text style={styles.empty} testID="watching-live">{statusLine}</Text> : null}
        </View>
      )}

      {shown ? (
        <View pointerEvents="box-none" style={[styles.hudRow, { left: hudPadL, right: 12, bottom: hudBottom }]}>
          <Pressable
            onPress={zoomed ? reset : undefined}
            style={styles.pill}
            accessibilityRole="button"
            accessibilityLabel={zoomed ? "Reset zoom" : "Zoom level"}
            testID={zoomed ? "live-zoom-reset" : "live-zoom-level"}
            hitSlop={8}
          >
            <Text style={styles.pillText}>
              {zoomLabel(committed)}
              {zoomed ? <Text> · <Text style={styles.reset}>Reset</Text></Text> : !hideVersion && version && W > 300 ? <Text style={{ color: colors.ink3 }}> · v{version}</Text> : null}
            </Text>
          </Pressable>
          {isLandscape && onToggleChat ? (
            <Pressable onPress={onToggleChat} style={styles.circle} accessibilityRole="button" accessibilityLabel={chatCollapsed ? "Show chat" : "Hide chat"} testID="live-toggle-chat" hitSlop={6}>
              <Icon name="sidebar" size={16} color={colors.ink} />
            </Pressable>
          ) : null}
          {statusLine ? <Text style={styles.pillText} testID="watching-live">{statusLine}</Text> : <View style={{ flex: 1 }} pointerEvents="none" />}
          <LiveAnnotationsToggle enabled={showLabels} onToggle={toggleLabels} night={night} compact />
          <CanvasTintToggle />
          <View>
            <Animated.View pointerEvents={zoomed ? "none" : "auto"} style={fitOnly}>
              <Pressable onPress={() => setFullscreen(true)} style={styles.circle} accessibilityRole="button" accessibilityLabel="Open fullscreen live view" testID="live-open-fullscreen" hitSlop={10}>
                <Icon name="expand" size={16} color={colors.ink} />
              </Pressable>
            </Animated.View>
            <Animated.View pointerEvents="none" style={[styles.mini, { width: miniW, height: MINI_H }, zoomedOnly]} testID="live-minimap">
              <Image source={{ uri: shown }} style={{ width: miniW, height: MINI_H }} resizeMode="cover" />
              <Animated.View style={[styles.miniRect, rectStyle]} />
            </Animated.View>
          </View>
        </View>
      ) : null}

      {pinsEnabled && shown ? (
        <LiveImagePinsOverlay
          partyId={String(partyId)}
          role={pinRole}
          closed={pinsClosed}
          aspect={aspect}
          view={pinView}
          imageBox={{ left: (W - cover.w) / 2, top: inset + (stageH - cover.h) / 2, width: cover.w, height: cover.h }}
          canModerate={canModeratePins}
        />
      ) : null}

      <FullscreenLive visible={fullscreen} onClose={() => setFullscreen(false)} uri={uri ?? shown} title={title} subs={accepted} fullUri={fullUri} fullCurrent={fullCurrent}
        tileMeta={stack?.tiles ?? null} server={server} stackId={annotationStackId} />
    </View>
  );
}

const styles = StyleSheet.create({
  stage: { backgroundColor: "#02050A", overflow: "hidden", alignItems: "center", justifyContent: "center" },
  emptyWrap: { alignItems: "center", gap: 16, paddingHorizontal: 24, paddingTop: 40 },
  empty: { color: colors.ink2, textAlign: "center", fontSize: 14, lineHeight: 19, fontFamily: font.r },
  emptyBtn: { height: 50, borderRadius: 25, backgroundColor: colors.pri, paddingHorizontal: 24, alignItems: "center", justifyContent: "center",
    shadowColor: colors.pri, shadowOpacity: 0.35, shadowRadius: 12, shadowOffset: { width: 0, height: 8 } },
  emptyBtnText: { color: colors.priInk, fontSize: 16, fontFamily: font.b },
  hudRow: { position: "absolute", flexDirection: "row", alignItems: "flex-end", gap: 8 },
  pill: { height: 28, borderRadius: 14, backgroundColor: colors.hud, borderWidth: 1, borderColor: colors.hair, paddingHorizontal: 10, justifyContent: "center" },
  pillText: { color: colors.ink, fontSize: 12, fontFamily: font.sb },
  reset: { color: colors.pri, fontFamily: font.b },
  circle: { width: 32, height: 32, borderRadius: 16, backgroundColor: colors.hud, borderWidth: 1, borderColor: colors.hair, alignItems: "center", justifyContent: "center" },
  mini: { position: "absolute", right: 0, bottom: 0, borderRadius: 8, overflow: "hidden", borderWidth: 1, borderColor: "rgba(255,255,255,0.18)", backgroundColor: "#000" },
  miniRect: { position: "absolute", borderWidth: 1.5, borderColor: colors.pri, borderRadius: 2 },
});
