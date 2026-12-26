import { useCallback, useEffect, useMemo, useState } from "react";
import {
  COMPARE_SPLIT_DEFAULT,
  clampSplit,
  resolveCompareSources,
  splitFromDrag,
  splitFromKey,
  splitFromPointer,
  type CompareSources,
  type CompareStack,
} from "./liveCompare";

export function useLiveCompare(stack: CompareStack | null | undefined, server = "") {
  const sources: CompareSources | null = useMemo(() => resolveCompareSources(stack, server), [stack, server]);
  const [enabled, setEnabled] = useState(false);
  const [split, setSplitState] = useState(COMPARE_SPLIT_DEFAULT);

  useEffect(() => {
    if (!sources) setEnabled(false);
  }, [sources]);

  const setSplit = useCallback((value: number) => {
    setSplitState(clampSplit(value));
  }, []);

  const toggle = useCallback(() => {
    setEnabled((on) => (sources ? !on : false));
  }, [sources]);

  const onPointer = useCallback((clientX: number, left: number, width: number) => {
    setSplitState(splitFromPointer(clientX, left, width));
  }, []);

  const onDrag = useCallback((startSplit: number, dx: number, width: number) => {
    setSplitState(splitFromDrag(startSplit, dx, width));
  }, []);

  const onKey = useCallback((key: string) => {
    setSplitState((now) => splitFromKey(now, key));
  }, []);

  return {
    available: !!sources,
    enabled: enabled && !!sources,
    split,
    sources,
    setEnabled,
    setSplit,
    toggle,
    onPointer,
    onDrag,
    onKey,
  };
}
