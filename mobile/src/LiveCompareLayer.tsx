// Isolated Live View overlay: Compare toggle in the bottom micro-dock + Observatory Glass wipe.
import { useEffect } from "react";
import { Platform, StyleSheet, View } from "react-native";
import { LiveCompareSlider, LiveCompareToggle } from "./LiveCompareSlider";
import { ensureCompareCss, webClass } from "./liveCompare";
import { useLiveCompare } from "./useLiveCompare";
import type { CompareStack } from "./liveCompare";

export function LiveCompareLayer({
  stack, server, width, height, dockBottom = 48, dockLeft = 12,
}: {
  stack: CompareStack | null | undefined;
  server: string;
  width: number;
  height: number;
  dockBottom?: number;
  dockLeft?: number;
  toggleTop?: number;
  toggleRight?: number;
}) {
  const compare = useLiveCompare(stack, server);
  useEffect(() => { ensureCompareCss(); }, []);
  if (!compare.available || !compare.sources) return null;
  return (
    <View pointerEvents="box-none" style={StyleSheet.absoluteFill} testID="live-stack-compare">
      {compare.enabled ? (
        <View style={StyleSheet.absoluteFill}>
          <LiveCompareSlider
            left={compare.sources.leftUrl}
            right={compare.sources.rightUrl}
            leftLabel={compare.sources.leftLabel}
            rightLabel={compare.sources.rightLabel}
            width={width}
            height={height}
            split={compare.split}
            onSplit={compare.setSplit}
            onPointer={compare.onPointer}
            onDrag={compare.onDrag}
            onKey={compare.onKey}
          />
        </View>
      ) : null}
      <View
        pointerEvents="box-none"
        style={[styles.dock, { bottom: dockBottom, left: dockLeft }]}
        {...(Platform.OS === "web" ? webClass("sp-compare-dock") : {})}
      >
        <LiveCompareToggle on={compare.enabled} onPress={compare.toggle} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  dock: { position: "absolute", zIndex: 12, flexDirection: "row", alignItems: "center" },
});
