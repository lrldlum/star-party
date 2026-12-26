import { useEffect, useRef, useState } from "react";
import {
  ARRIVAL_TOAST_MS,
  dismissArrival,
  emptyArrivalState,
  ensureArrivalTokens,
  observeArrival,
  readArrivalMuted,
  snapshotFromLive,
  writeArrivalMuted,
  type ArrivalSnapshot,
  type ArrivalState,
  type ArrivalToast,
} from "./subArrival";

export function useSubArrivalMoments(
  stack: unknown,
  telemetry?: unknown,
  partyKey?: string | number | null,
) {
  const [state, setState] = useState<ArrivalState>(emptyArrivalState);
  const [muted, setMutedState] = useState(() => readArrivalMuted());
  const stateRef = useRef(state);
  stateRef.current = state;
  const mutedRef = useRef(muted);
  mutedRef.current = muted;

  useEffect(() => {
    ensureArrivalTokens();
  }, []);

  useEffect(() => {
    setState(emptyArrivalState());
  }, [partyKey]);

  useEffect(() => {
    const snap: ArrivalSnapshot = snapshotFromLive(stack as any, telemetry as any);
    setState((prev) => observeArrival(prev, snap, Date.now(), mutedRef.current));
  }, [stack, telemetry]);

  useEffect(() => {
    if (!state.toast) return undefined;
    const wait = Math.max(0, ARRIVAL_TOAST_MS - (Date.now() - state.toast.shownAt));
    const timer = setTimeout(() => {
      setState((prev) => (prev.toast && Date.now() - prev.toast.shownAt >= ARRIVAL_TOAST_MS - 20 ? dismissArrival(prev) : prev));
    }, wait);
    return () => clearTimeout(timer);
  }, [state.toast]);

  const setMuted = (next: boolean) => {
    writeArrivalMuted(next);
    setMutedState(next);
    if (next) setState((prev) => dismissArrival(prev));
  };

  const toast: ArrivalToast | null = muted ? null : state.toast;
  return { toast, muted, setMuted, snapshot: snapshotFromLive(stack as any, telemetry as any) };
}
