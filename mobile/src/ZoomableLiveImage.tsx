// Inline pinch-and-zoom live target canvas for the livestream Live View.
// Supports smooth 2-finger pinch (1x-8x), 1-finger pan while zoomed, double-tap fit <-> 2x,
// automatic full-resolution upgrade when zoomed deep, seamless sub updates without blank flashes
// or zoom resets, and automatic pan re-clamping on portrait <-> landscape rotation.
import { useEffect, useMemo, useRef, useState, type ComponentRef } from "react";
import { Image, PanResponder, PixelRatio, Pressable, StyleSheet, Text, View, type GestureResponderEvent } from "react-native";
import { FullscreenLive } from "./FullscreenLive";
import { activityLines } from "./asiair/job";
import { useAsiair } from "./asiair/rn/controller";
import { diag } from "./diag";
import { pinchCenterInBox } from "./liveLayout";
import { colors } from "./theme";
import { clampPan, doubleTap, fitSize, fullIsCurrent, pinch, wantsFullRes, zoomLabel, type View2D } from "./zoom";

const PREVIEW_PX = 1200;

type Props = {
  stack: any;
  server: string;
  partyId: string;
  width: number;
  height: number;
  title?: string;
};

export function ZoomableLiveImage({ stack, server, partyId, width, height, title = "" }: Props) {
  const s = useAsiair();
  const uri = stack?.preview_url ? server + stack.preview_url : null;
  const fullUri = stack?.full_url ? server + stack.full_url : null;
  const fullCurrent = fullIsCurrent(stack?.full_subs, stack?.preview_subs);

  const [aspect, setAspect] = useState(1.5);
  const [view, setView] = useState<View2D>({ scale: 1, x: 0, y: 0 });
  const [shown, setShown] = useState<string | null>(null);
  const [fullShown, setFullShown] = useState<string | null>(null);
  const [fullWanted, setFullWanted] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);

  const boxRef = useRef<ComponentRef<typeof View> | null>(null);
  const originRef = useRef({ x: 0, y: 0 });
  const fit = fitSize(Math.max(1, width), Math.max(1, height), aspect);
  const stateRef = useRef({ view, fit, width, height });
  stateRef.current = { view, fit, width, height };

  const measureBox = () => {
    boxRef.current?.measureInWindow((x: number, y: number) => {
      if (Number.isFinite(x) && Number.isFinite(y)) originRef.current = { x, y };
    });
  };

  useEffect(() => {
    if (uri) Image.getSize(uri, (w, h) => h && setAspect(w / h), () => {});
  }, [uri]);

  // Re-clamp pan smoothly when rotating between portrait and landscape or resizing above the upload bar.
  useEffect(() => {
    setView((prev) => clampPan(prev, Math.max(1, width), Math.max(1, height), fit.w, fit.h));
  }, [width, height, fit.w, fit.h]);

  useEffect(() => {
    if (wantsFullRes(view.scale, fit.w, PREVIEW_PX, PixelRatio.get())) setFullWanted(true);
  }, [view.scale, fit.w]);

  const gesture = useRef({ start: view, d0: 0, lastTap: 0, moved: false, touches: 0 });
  const responder = useMemo(
    () =>
      PanResponder.create({
        onStartShouldSetPanResponder: () => true,
        onMoveShouldSetPanResponder: (e, gs) =>
          e.nativeEvent.touches.length >= 2 ||
          stateRef.current.view.scale > 1.01 ||
          Math.abs(gs.dx) + Math.abs(gs.dy) > 4,
        onPanResponderTerminationRequest: () => false,
        onPanResponderGrant: (e) => {
          measureBox();
          gesture.current = {
            ...gesture.current,
            start: stateRef.current.view,
            d0: 0,
            moved: false,
            touches: e.nativeEvent.touches.length,
          };
        },
        onPanResponderMove: (e: GestureResponderEvent, gs) => {
          const { view: v, fit: f, width: bw, height: bh } = stateRef.current;
          const touches = e.nativeEvent.touches;
          if (touches.length >= 2) {
            const d = Math.hypot(
              touches[0].pageX - touches[1].pageX,
              touches[0].pageY - touches[1].pageY,
            );
            if (!gesture.current.d0 || gesture.current.touches < 2) {
              gesture.current.d0 = d;
              gesture.current.start = v;
              gesture.current.touches = 2;
            }
            const midX = (touches[0].pageX + touches[1].pageX) / 2;
            const midY = (touches[0].pageY + touches[1].pageY) / 2;
            const { cx, cy } = pinchCenterInBox(midX, midY, originRef.current.x, originRef.current.y, bw, bh);
            setView(clampPan(pinch(gesture.current.start, gesture.current.d0, d, cx, cy), bw, bh, f.w, f.h));
            gesture.current.moved = true;
            return;
          }
          if (Math.abs(gs.dx) + Math.abs(gs.dy) > 6) gesture.current.moved = true;
          if (gesture.current.touches >= 2) return; // finger lifted after a pinch: avoid sudden jump
          if (gesture.current.start.scale > 1.01) {
            const st = gesture.current.start;
            setView(clampPan({ scale: st.scale, x: st.x + gs.dx, y: st.y + gs.dy }, bw, bh, f.w, f.h));
          }
        },
        onPanResponderRelease: (e) => {
          if (gesture.current.moved) return;
          const now = Date.now();
          if (now - gesture.current.lastTap < 300) {
            const { view: v, fit: f, width: bw, height: bh } = stateRef.current;
            const { cx, cy } = pinchCenterInBox(
              e.nativeEvent.pageX,
              e.nativeEvent.pageY,
              originRef.current.x,
              originRef.current.y,
              bw,
              bh,
            );
            setView(clampPan(doubleTap(v, cx, cy), bw, bh, f.w, f.h));
            gesture.current.lastTap = 0;
          } else {
            gesture.current.lastTap = now;
          }
        },
      }),
    [],
  );

  const job = s.job && s.job.partyId === String(partyId) ? s.job : null;
  const received = stack?.received_count ?? stack?.accepted_count ?? 0;
  const accepted = stack?.accepted_count ?? 0;

  let empty = "Waiting for the first sub. Tap ASIAIR to start stacking.";
  if (received > 0) empty = `Stacking first subs… (${received} received)`;
  else if (job && s.progress && !s.progress.done) {
    const now = activityLines(s.transfer, s.upload);
    empty = `Your lights go first · ${s.progress.label}${now.length ? `\n${now.join("\n")}` : ""}`;
  } else if (s.watch?.status === "watching" && s.watch.partyId === String(partyId)) {
    empty = "Watching the ASIAIR for the first new sub…";
  }

  const fullSrc = fullWanted && fullUri && fullCurrent ? fullUri : null;
  const zoomed = view.scale > 1.02;

  return (
    <View
      ref={boxRef}
      onLayout={measureBox}
      style={[styles.stage, { width, height }]}
      testID="live-stage-image"
      {...responder.panHandlers}
    >
      {shown || uri ? (
        <View
          pointerEvents="none"
          style={{
            position: "absolute",
            left: (width - fit.w) / 2,
            top: (height - fit.h) / 2,
            width: fit.w,
            height: fit.h,
            transform: [{ translateX: view.x }, { translateY: view.y }, { scale: view.scale }],
          }}
        >
          {shown ? (
            <Image
              source={{ uri: shown }}
              style={{ position: "absolute", width: fit.w, height: fit.h }}
              resizeMode="contain"
              testID="live-preview"
            />
          ) : null}
          {uri && uri !== shown ? (
            <Image
              key={uri}
              source={{ uri }}
              style={{ position: "absolute", width: fit.w, height: fit.h, opacity: shown ? 0 : 1 }}
              resizeMode="contain"
              onLoad={() => {
                if (!shown) {
                  diag("first_preview_seen", {
                    jobId: job?.id,
                    partyId: String(partyId),
                    version: Number((uri.match(/[?&]v=(\d+)/) || [])[1]) || null,
                    accepted,
                  });
                }
                setShown(uri);
              }}
            />
          ) : null}
          {fullShown && fullCurrent ? (
            <Image
              source={{ uri: fullShown }}
              style={{ position: "absolute", width: fit.w, height: fit.h }}
              resizeMode="contain"
            />
          ) : null}
          {fullSrc && fullSrc !== fullShown ? (
            <Image
              key={fullSrc}
              source={{ uri: fullSrc }}
              style={{ position: "absolute", width: fit.w, height: fit.h, opacity: 0 }}
              resizeMode="contain"
              onLoad={() => setFullShown(fullSrc)}
            />
          ) : null}
        </View>
      ) : (
        <Text style={styles.empty} testID="live-empty">{empty}</Text>
      )}

      {zoomed ? (
        <Pressable
          onPress={() => setView({ scale: 1, x: 0, y: 0 })}
          style={styles.zoomPill}
          accessibilityRole="button"
          accessibilityLabel="Reset zoom"
          testID="live-zoom-reset"
          hitSlop={8}
        >
          <Text style={styles.zoomText}>
            {zoomLabel(view.scale)}
            {fullShown && fullCurrent && wantsFullRes(view.scale, fit.w, PREVIEW_PX, PixelRatio.get()) ? " · full res" : ""} · Reset
          </Text>
        </Pressable>
      ) : null}

      {shown ? (
        <Pressable
          onPress={() => setFullscreen(true)}
          style={styles.expandBtn}
          accessibilityRole="button"
          accessibilityLabel="Open fullscreen live view"
          testID="live-open-fullscreen"
          hitSlop={10}
        >
          <Text style={styles.expandIcon}>⤢</Text>
        </Pressable>
      ) : null}

      <FullscreenLive
        visible={fullscreen}
        onClose={() => setFullscreen(false)}
        uri={uri ?? shown}
        title={title}
        subs={accepted}
        fullUri={fullUri}
        fullCurrent={fullCurrent}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  stage: {
    backgroundColor: "#03080d",
    overflow: "hidden",
    alignItems: "center",
    justifyContent: "center",
  },
  empty: { color: colors.muted, textAlign: "center", paddingHorizontal: 24, fontSize: 13 },
  zoomPill: {
    position: "absolute",
    left: 10,
    bottom: 10,
    backgroundColor: "rgba(7, 16, 24, 0.82)",
    borderColor: "rgba(255, 255, 255, 0.16)",
    borderWidth: 1,
    borderRadius: 999,
    paddingHorizontal: 10,
    paddingVertical: 4,
  },
  zoomText: { color: colors.ink, fontSize: 12, fontWeight: "600" },
  expandBtn: {
    position: "absolute",
    right: 10,
    top: 10,
    width: 32,
    height: 32,
    borderRadius: 16,
    backgroundColor: "rgba(7, 16, 24, 0.72)",
    borderColor: "rgba(255, 255, 255, 0.14)",
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  expandIcon: { color: colors.ink, fontSize: 16, fontWeight: "600" },
});
