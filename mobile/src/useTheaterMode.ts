// Theater Mode hook: enter/exit, auto-fading HUD, keyboard shortcuts, activity wake.
import { useCallback, useEffect, useRef, useState } from "react";
import { Platform } from "react-native";
import {
  createTheaterController,
  ensureTheaterCss,
  HUD_FADE_MS,
  type TheaterKeyLike,
  type TheaterSnapshot,
} from "./theaterMode";

export type TheaterModeApi = TheaterSnapshot & {
  enter: () => void;
  exit: () => void;
  toggle: () => void;
  wake: () => void;
  toggleHudPin: () => void;
  setHudPinned: (pinned: boolean) => void;
};

const IDLE: TheaterSnapshot = { active: false, hudVisible: true, hudPinned: false };

export function useTheaterMode(enabled = true, fadeMs = HUD_FADE_MS): TheaterModeApi {
  const [snap, setSnap] = useState<TheaterSnapshot>(IDLE);
  const ctlRef = useRef<ReturnType<typeof createTheaterController> | null>(null);
  if (!ctlRef.current) {
    ctlRef.current = createTheaterController({ fadeMs, onChange: setSnap });
  }

  useEffect(() => {
    const ctl = ctlRef.current;
    return () => { ctl?.dispose(); };
  }, []);

  useEffect(() => {
    if (!enabled) return undefined;
    if (Platform.OS === "web") {
      try {
        ensureTheaterCss((globalThis as { document?: Parameters<typeof ensureTheaterCss>[0] }).document);
      } catch { /* native webview without DOM helpers */ }
    }
    const target = (globalThis as { window?: Window }).window;
    if (!target?.addEventListener) return undefined;

    const onKey = (event: KeyboardEvent) => {
      const action = ctlRef.current?.handleKey(event as TheaterKeyLike);
      if (action) event.preventDefault();
    };
    const onActivity = () => { ctlRef.current?.activity(); };

    target.addEventListener("keydown", onKey);
    target.addEventListener("pointermove", onActivity);
    target.addEventListener("pointerdown", onActivity);
    target.addEventListener("touchstart", onActivity, { passive: true });
    target.addEventListener("wheel", onActivity, { passive: true });
    return () => {
      target.removeEventListener("keydown", onKey);
      target.removeEventListener("pointermove", onActivity);
      target.removeEventListener("pointerdown", onActivity);
      target.removeEventListener("touchstart", onActivity);
      target.removeEventListener("wheel", onActivity);
    };
  }, [enabled]);

  const enter = useCallback(() => { ctlRef.current?.enter(); }, []);
  const exit = useCallback(() => { ctlRef.current?.exit(); }, []);
  const toggle = useCallback(() => { ctlRef.current?.toggle(); }, []);
  const wake = useCallback(() => { ctlRef.current?.activity(); }, []);
  const toggleHudPin = useCallback(() => { ctlRef.current?.toggleHudPin(); }, []);
  const setHudPinned = useCallback((pinned: boolean) => { ctlRef.current?.setHudPinned(pinned); }, []);

  return { ...snap, enter, exit, toggle, wake, toggleHudPin, setHudPinned };
}
