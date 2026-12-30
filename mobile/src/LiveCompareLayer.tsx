// Isolated Live View overlay: Compare toggle in the zoom/HUD bar + Observatory Glass wipe.
import { useEffect, useLayoutEffect, useState } from "react";
import { Platform, StyleSheet, View } from "react-native";
// @ts-expect-error react-dom ships no type declarations in this project
import { createPortal } from "react-dom";
import { LiveCompareSlider, LiveCompareToggle } from "./LiveCompareSlider";
import { ensureCompareCss, webClass } from "./liveCompare";
import { useLiveCompare } from "./useLiveCompare";
import type { CompareStack } from "./liveCompare";
import { themedSheet } from "./themedStyles";

function theaterOpen(): boolean {
  if (typeof document === "undefined") return false;
  const theater = document.querySelector("[data-testid=theater-live]");
  if (!theater) return false;
  const rect = theater.getBoundingClientRect();
  return rect.width > 40 && rect.height > 40;
}

function compareToggleHost(): Element | null {
  if (typeof document === "undefined") return null;
  if (theaterOpen()) {
    return document.querySelector("[data-testid=theater-hud-bottom]")
      || document.querySelector("[data-testid=theater-live] .micro")
      || document.querySelector("[data-testid=theater-telemetry]");
  }
  return document.querySelector(".sb-concept.og-live .micro")
    || document.querySelector(".sb-live-tools")
    || document.querySelector(".sb-live-zoom");
}

export function LiveCompareLayer({
  stack, server, width, height, dockBottom = 108, dockLeft = 12, owner = "stage", onEnabledChange,
}: {
  stack: CompareStack | null | undefined;
  server: string;
  width: number;
  height: number;
  dockBottom?: number;
  dockLeft?: number;
  toggleTop?: number;
  toggleRight?: number;
  owner?: "stage" | "theater";
  onEnabledChange?: (enabled: boolean) => void;
}) {
  const compare = useLiveCompare(stack, server);
  const [host, setHost] = useState<Element | null>(null);
  const [inTheater, setInTheater] = useState(false);
  useEffect(() => { onEnabledChange?.(compare.enabled); }, [compare.enabled, onEnabledChange]);
  useEffect(() => { ensureCompareCss(); }, []);
  useLayoutEffect(() => {
    if (Platform.OS !== "web") return;
    let tries = 0;
    const place = () => {
      setInTheater(theaterOpen());
      const next = compareToggleHost();
      if (next) setHost(next);
      else if (tries < 40) {
        tries += 1;
        window.setTimeout(place, 50);
      }
    };
    place();
    const timer = window.setInterval(place, 250);
    return () => window.clearInterval(timer);
  }, [compare.available]);
  if (!compare.available || !compare.sources) return null;
  if (owner === "stage" && inTheater) return null;
  const toggle = <LiveCompareToggle on={compare.enabled} onPress={compare.toggle} />;
  const portaled = Platform.OS === "web" && host
    ? createPortal(<span className="sp-compare-dock" data-testid="live-compare-dock" style={{ position: "relative", zIndex: 26, pointerEvents: "auto" }}>{toggle}</span>, host)
    : null;
  return (
    <View pointerEvents="box-none" style={[StyleSheet.absoluteFill, styles.layer, owner === "theater" ? styles.theaterLayer : null]} testID="live-stack-compare">
      {compare.enabled ? (
        <View style={StyleSheet.absoluteFill} pointerEvents="box-none">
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
      {portaled}
      {!portaled ? (
        <View
          pointerEvents="box-none"
          style={[styles.dock, { bottom: dockBottom, left: dockLeft }]}
          {...(Platform.OS === "web" ? webClass("sp-compare-dock") : {})}
        >
          {toggle}
        </View>
      ) : null}
    </View>
  );
}

const styles = themedSheet(() => ({
  layer: { zIndex: 18 },
  theaterLayer: { zIndex: 36 },
  dock: { position: "absolute", zIndex: 26, flexDirection: "row", alignItems: "center" },
}));
