// Toggleable catalog labels on the live stack. Off by default, red-light safe,
// and independent of the More panel / FOV / Frames overlays.
import { useCallback, useEffect, useMemo, useState } from "react";
import { Platform, Pressable, Text, View } from "react-native";
import { api } from "./api";
import {
  annotationColors,
  annotationLabel,
  declutterLabels,
  readLabelsPref,
  visibleAnnotations,
  wcsStatusLabel,
  writeLabelsPref,
  type AnnotationObject,
  type AnnotationPayload,
} from "./liveAnnotations";
import { webStore } from "./nightTheme";

type OverlayProps = {
  stackId: string | null | undefined;
  enabled: boolean;
  night?: boolean;
  width?: number;
  height?: number;
  version?: number | string | null;
};

type ToggleProps = {
  enabled: boolean;
  onToggle: (next: boolean) => void;
  night?: boolean;
  compact?: boolean;
};

function persistStore() {
  if (Platform.OS === "web") return webStore();
  return null;
}

export function useLiveLabels(defaultOn = false): [boolean, (next?: boolean) => void] {
  const [on, setOn] = useState(() => readLabelsPref(persistStore()) || defaultOn);
  const toggle = useCallback((next?: boolean) => {
    setOn((current) => {
      const value = next == null ? !current : next;
      writeLabelsPref(persistStore(), value);
      return value;
    });
  }, []);
  return [on, toggle];
}

export function LiveAnnotationsToggle({ enabled, onToggle, night = false, compact = false }: ToggleProps) {
  const paint = annotationColors(night);
  return (
    <Pressable
      onPress={() => onToggle(!enabled)}
      accessibilityRole="button"
      accessibilityLabel={enabled ? "Hide catalog labels" : "Show catalog labels"}
      accessibilityState={{ selected: enabled }}
      testID="live-toggle-labels"
      style={{
        borderWidth: 1,
        borderColor: enabled ? paint.stroke : (night ? "rgba(255,36,20,0.35)" : "rgba(255,255,255,0.18)"),
        backgroundColor: night ? "rgba(0,0,0,0.55)" : "rgba(8,12,22,0.62)",
        borderRadius: 14,
        paddingHorizontal: compact ? 8 : 10,
        paddingVertical: compact ? 4 : 6,
      }}
    >
      <Text style={{ color: enabled ? paint.text : paint.muted, fontSize: compact ? 11 : 12, fontWeight: "600" }}>
        {enabled ? "Labels on" : "Labels"}
      </Text>
    </Pressable>
  );
}

export function LiveAnnotationsOverlay({ stackId, enabled, night = false, width = 0, height = 0, version }: OverlayProps) {
  const [payload, setPayload] = useState<AnnotationPayload | null>(null);
  const paint = annotationColors(!!night);

  useEffect(() => {
    if (!enabled || !stackId) {
      setPayload(null);
      return undefined;
    }
    let stop = false;
    const load = async () => {
      try {
        const body = await api(`/api/stacks/${encodeURIComponent(stackId)}/annotations`);
        if (!stop) setPayload(body);
      } catch {
        if (!stop) setPayload({ objects: [], wcs: { status: "unavailable" } });
      }
    };
    void load();
    const timer = setInterval(() => void load(), 8000);
    return () => { stop = true; clearInterval(timer); };
  }, [enabled, stackId, version]);

  const objects = useMemo(() => {
    const rows = visibleAnnotations(payload?.objects);
    if (width > 0 && height > 0) return declutterLabels(rows, width, height);
    return rows;
  }, [payload, width, height]);

  if (!enabled) return null;

  const status = wcsStatusLabel(payload);
  return (
    <View pointerEvents="none" style={{ position: "absolute", left: 0, right: 0, top: 0, bottom: 0 }} testID="live-annotations-overlay">
      {objects.map((object) => (
        <AnnotationMark key={object.catalog_id || object.id} object={object} paint={paint} width={width} height={height} />
      ))}
      {status ? (
        <Text
          testID="live-annotations-wcs"
          style={{
            position: "absolute",
            left: 8,
            top: 8,
            color: paint.muted,
            fontSize: 10,
            backgroundColor: paint.halo,
            paddingHorizontal: 6,
            paddingVertical: 2,
            overflow: "hidden",
            borderRadius: 8,
          }}
        >
          {status}{payload?.wcs?.approximate ? " · approx" : ""}
        </Text>
      ) : null}
    </View>
  );
}

function AnnotationMark({
  object, paint, width, height,
}: {
  object: AnnotationObject;
  paint: ReturnType<typeof annotationColors>;
  width: number;
  height: number;
}) {
  const boxW = width > 0 ? width : 1;
  const boxH = height > 0 ? height : 1;
  const cx = object.x * boxW;
  const cy = object.y * boxH;
  const rx = Math.max(5, (object.ellipse?.rx || 0) * boxW);
  const ry = Math.max(5, (object.ellipse?.ry || 0) * boxH);
  const markW = object.ellipse ? Math.min(rx * 2, boxW * 0.7) : 10;
  const markH = object.ellipse ? Math.min(ry * 2, boxH * 0.7) : 10;
  const showLabel = object.show_label !== false;
  const positioned = width > 0 && height > 0;
  return (
    <View
      testID={`live-annotation-${object.catalog_id || object.id}`}
      style={positioned
        ? { position: "absolute", left: cx, top: cy, width: 0, height: 0 }
        : { position: "absolute", left: `${object.x * 100}%`, top: `${object.y * 100}%`, width: 0, height: 0 }}
    >
      <View
        testID={`live-annotation-mark-${object.catalog_id || object.id}`}
        style={{
          position: "absolute",
          left: -markW / 2,
          top: -markH / 2,
          width: markW,
          height: markH,
          borderRadius: 999,
          borderWidth: 1,
          borderColor: paint.stroke,
          backgroundColor: paint.fill,
        }}
      />
      {showLabel ? (
        <Text
          testID={`live-annotation-label-${object.catalog_id || object.id}`}
          numberOfLines={1}
          style={{
            position: "absolute",
            left: markW / 2 + 3,
            top: -8,
            color: paint.text,
            fontSize: 10,
            textShadowColor: paint.halo,
            textShadowRadius: 3,
            width: 140,
          }}
        >
          {annotationLabel(object)}
        </Text>
      ) : null}
    </View>
  );
}
