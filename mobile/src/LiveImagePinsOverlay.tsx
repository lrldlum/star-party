// Live pins on the stack: drop a short note at a tap, keep markers locked to normalized
// image coordinates through pan/zoom, and stay read-only for spectators.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Platform } from "react-native";
import {
  Animated, Pressable, StyleSheet, Text, TextInput, View,
  type GestureResponderEvent, type LayoutChangeEvent,
} from "react-native";
import { api, getServer, getToken, isSameOriginWeb } from "./api";
import {
  canDropPins, containedImageBox, dropPinRequested, mergePinEvent, pinColor, pinPercent,
  PIN_NOTE_MAX, PIN_POPOVER_Z, pinsAreReadOnly, placePopover, sanitizePinNote,
  stagePointToNorm, stageTapFromEvent, type ImageBox, type LivePin, type ViewXform,
} from "./livePins";
import { subscribeParty } from "./partySocket";
import { webProfileName } from "./storage/webProfile";
import { colors, font } from "./theme";
import { useNightMode } from "./NightMode";
import { measureLiveSafeZone } from "./liveSafeZone";
import { themedSheet } from "./themedStyles";

type Props = {
  partyId: string;
  role?: string | null;
  closed?: boolean;
  spectatorToken?: string | null;
  aspect?: number;
  view?: ViewXform;
  imageBox?: ImageBox | null;
  canModerate?: boolean;
  compact?: boolean;
};

export function LiveImagePinsOverlay({
  partyId, role = null, closed = false, spectatorToken = null, aspect = 1.5,
  view = { scale: 1, x: 0, y: 0 }, imageBox = null, canModerate = false, compact = false,
}: Props) {
  const { night } = useNightMode();
  const spectatorPage = !!spectatorToken;
  const readOnly = pinsAreReadOnly(role, spectatorPage);
  const dropAllowed = canDropPins(role, spectatorPage, closed);
  const [pins, setPins] = useState<LivePin[]>([]);
  const [visible, setVisible] = useState(true);
  const [dropMode, setDropMode] = useState(false);
  const [stage, setStage] = useState({ width: 1, height: 1 });
  const [draftAt, setDraftAt] = useState<{ x: number; y: number; stageX: number; stageY: number } | null>(null);
  const [draft, setDraft] = useState("");
  const [openId, setOpenId] = useState<string | number | null>(null);
  const [fresh, setFresh] = useState<Record<string, boolean>>({});
  const [error, setError] = useState("");
  const known = useRef<Set<string>>(new Set());
  const primed = useRef(false);
  const wrapRef = useRef<any>(null);
  const dropModeRef = useRef(dropMode);
  dropModeRef.current = dropMode;
  const [safe, setSafe] = useState({ top: 58, right: 12 });
  useEffect(() => {
    if (Platform.OS !== "web") return;
    const place = () => setSafe(measureLiveSafeZone(wrapRef.current));
    place();
    const timer = window.setInterval(place, 300);
    window.addEventListener("resize", place);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("resize", place);
    };
  }, []);

  const box = imageBox ?? containedImageBox(stage.width, stage.height, aspect);

  const load = useCallback(async () => {
    try {
      const path = spectatorToken
        ? `/api/spectate/${encodeURIComponent(spectatorToken)}/pins`
        : `/api/parties/${encodeURIComponent(partyId)}/pins`;
      const body = spectatorToken
        ? await fetch((await getServer()) + path, { cache: "no-store", credentials: "omit" }).then(async (response) => {
          if (!response.ok) throw new Error("pins");
          return response.json();
        })
        : await api(path);
      const next: LivePin[] = Array.isArray(body?.pins) ? body.pins : [];
      setPins((current) => {
        if (primed.current) {
          const incoming: Record<string, boolean> = {};
          for (const pin of next) {
            const key = String(pin.id);
            if (!known.current.has(key)) incoming[key] = true;
          }
          if (Object.keys(incoming).length) {
            setFresh((prev) => ({ ...prev, ...incoming }));
            setTimeout(() => {
              setFresh((prev) => {
                const copy = { ...prev };
                for (const key of Object.keys(incoming)) delete copy[key];
                return copy;
              });
            }, 1600);
          }
        }
        known.current = new Set(next.map((pin) => String(pin.id)));
        primed.current = true;
        return next;
      });
      setError("");
    } catch {
      setError("Pins are unavailable.");
    }
  }, [partyId, spectatorToken]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (spectatorToken) {
      const timer = setInterval(() => { void load(); }, 1500);
      return () => clearInterval(timer);
    }
    const unsubscribe = subscribeParty(String(partyId), {
      onMessage: (event: any) => {
        if (event?.type === "pin" || event?.type === "pin_delete") {
          setPins((current) => {
            const next = mergePinEvent(current, event);
            if (event.type === "pin" && event.pin) {
              const key = String(event.pin.id);
              if (!known.current.has(key)) {
                setFresh((prev) => ({ ...prev, [key]: true }));
                setTimeout(() => setFresh((prev) => {
                  const copy = { ...prev };
                  delete copy[key];
                  return copy;
                }), 1600);
              }
              known.current.add(key);
            }
            if (event.type === "pin_delete") known.current.delete(String(event.id));
            return next;
          });
        }
      },
      onOpen: () => { void load(); },
    }, { url: getServer, token: getToken, cookieSession: isSameOriginWeb() && !webProfileName() });
    const timer = setInterval(() => { void load(); }, 8000);
    return () => { unsubscribe(); clearInterval(timer); };
  }, [partyId, spectatorToken, load]);

  const onLayout = (event: LayoutChangeEvent) => {
    const { width, height } = event.nativeEvent.layout;
    setStage({ width: Math.max(1, width), height: Math.max(1, height) });
  };

  useEffect(() => {
    if (Platform.OS !== "web" || !dropAllowed) return undefined;
    const node: any = wrapRef.current;
    const target = node?.getScrollableNode?.() ?? node;
    if (!target?.addEventListener) return undefined;
    const onClick = (event: MouseEvent) => {
      if (!event.shiftKey || dropModeRef.current) return;
      const rect = target.getBoundingClientRect?.();
      if (!rect) return;
      openDraft(event.clientX - rect.left, event.clientY - rect.top);
    };
    target.addEventListener("click", onClick);
    return () => target.removeEventListener("click", onClick);
  }, [dropAllowed, box.left, box.top, box.width, box.height, view.scale, view.x, view.y]);

  const openDraft = (tapX: number, tapY: number) => {
    if (!dropAllowed) return;
    const norm = stagePointToNorm(tapX, tapY, box, view);
    if (!norm) return;
    setOpenId(null);
    setDraft("");
    setDraftAt({ ...norm, stageX: tapX, stageY: tapY });
    setDropMode(true);
  };

  const onStagePress = (event: GestureResponderEvent) => {
    const native = event.nativeEvent as any;
    const stageEl = wrapRef.current as { getBoundingClientRect?: () => { left: number; top: number } } | null;
    const tap = stageTapFromEvent(native, stageEl);
    const shiftKey = !!(native.shiftKey || native.modifierShift);
    if (!dropPinRequested({ dropMode, shiftKey })) return;
    openDraft(tap.x, tap.y);
  };

  const submit = async () => {
    if (!draftAt || !dropAllowed) return;
    const note = sanitizePinNote(draft);
    if (!note) { setError("Write a short note for this pin."); return; }
    try {
      const pin = await api(`/api/parties/${encodeURIComponent(partyId)}/pins`, {
        method: "POST",
        body: JSON.stringify({ x: draftAt.x, y: draftAt.y, note }),
      });
      setPins((current) => mergePinEvent(current, { type: "pin", pin }));
      known.current.add(String(pin.id));
      setDraftAt(null);
      setDraft("");
      setDropMode(false);
      setError("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The pin was not saved.");
    }
  };

  const remove = async (pin: LivePin) => {
    if (readOnly) return;
    if (!(pin.can_delete || pin.mine || canModerate)) return;
    try {
      await api(`/api/parties/${encodeURIComponent(partyId)}/pins/${encodeURIComponent(String(pin.id))}`, { method: "DELETE" });
      setPins((current) => mergePinEvent(current, { type: "pin_delete", id: pin.id }));
      setOpenId(null);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The pin was not deleted.");
    }
  };

  const selected = useMemo(() => pins.find((pin) => String(pin.id) === String(openId)) || null, [pins, openId]);
  const screenPoint = (pin: LivePin) => {
    const placed = pinPercent(pin);
    const left = box.left + (parseFloat(placed.left) / 100) * box.width;
    const top = box.top + (parseFloat(placed.top) / 100) * box.height;
    const scale = view.scale || 1;
    const cx = box.left + box.width / 2;
    const cy = box.top + box.height / 2;
    return { left: cx + (left - cx) * scale + view.x, top: cy + (top - cy) * scale + view.y };
  };
  const popover = draftAt
    ? placePopover(draftAt.stageX, draftAt.stageY, 220, 118, stage.width, stage.height)
    : selected
      ? (() => {
        const point = screenPoint(selected);
        return placePopover(point.left, point.top, 220, 96, stage.width, stage.height);
      })()
      : null;

  const ink = night ? "#ff2414" : "#F5F5F7";
  const muted = night ? "#ff6a5a" : colors.ink2;
  const panel = night ? "rgba(16,0,0,0.92)" : "rgba(8,12,22,0.92)";
  return (
    <View ref={wrapRef} pointerEvents="box-none" style={styles.wrap} onLayout={onLayout} testID="live-pins-overlay">
      <View pointerEvents="box-none" style={[styles.toolbar, { top: safe.top, right: safe.right }]} testID="live-pins-toolbar" {...(Platform.OS === "web" ? { className: "sp-pins-toolbar" } as object : {})}>
        {dropAllowed ? (
          <Pressable
            onPress={() => { setDropMode((on) => !on); setDraftAt(null); }}
            style={[styles.chip, dropMode && styles.chipOn, night && styles.chipNight]}
            accessibilityRole="button"
            accessibilityState={{ selected: dropMode }}
            testID="live-pins-drop-toggle"
          >
            <Text style={[styles.chipText, { color: ink }]}>{dropMode ? "Dropping pin…" : "Drop Pin"}</Text>
          </Pressable>
        ) : (
          <View style={[styles.chip, night && styles.chipNight]} testID="live-pins-readonly">
            <Text style={[styles.chipText, { color: muted }]}>Pins · read only</Text>
          </View>
        )}
        <Pressable
          onPress={() => setVisible((on) => !on)}
          style={[styles.chip, night && styles.chipNight]}
          accessibilityRole="switch"
          accessibilityState={{ checked: visible }}
          testID="live-pins-visibility"
        >
          <Text style={[styles.chipText, { color: ink }]}>{visible ? "Hide pins" : "Show pins"}</Text>
        </Pressable>
      </View>

      {dropMode && dropAllowed ? (
        <Pressable
          style={StyleSheet.absoluteFill}
          onPress={onStagePress}
          onLongPress={(event) => {
            const native = event.nativeEvent as any;
            const stageEl = wrapRef.current as { getBoundingClientRect?: () => { left: number; top: number } } | null;
            const tap = stageTapFromEvent(native, stageEl);
            openDraft(tap.x, tap.y);
          }}
          delayLongPress={380}
          testID="live-pins-drop-layer"
        />
      ) : null}

      {visible ? pins.map((pin) => {
        const point = screenPoint(pin);
        return (
          <Pressable
            key={String(pin.id)}
            onPress={() => { setDraftAt(null); setOpenId(pin.id); }}
            style={[styles.marker, { left: point.left - 9, top: point.top - 9, borderColor: pinColor(pin, night) }]}
            testID={`live-pin-${pin.id}`}
            accessibilityRole="button"
            accessibilityLabel={`${pin.author || "Member"}: ${pin.note}`}
          >
            <View style={[styles.markerDot, { backgroundColor: pinColor(pin, night) }]} />
            {fresh[String(pin.id)] ? (
              <Animated.View style={[styles.callout, night && styles.calloutNight]} testID={`live-pin-callout-${pin.id}`}>
                <Text style={[styles.calloutText, { color: ink }]} numberOfLines={2}>{pin.note}</Text>
              </Animated.View>
            ) : null}
          </Pressable>
        );
      }) : null}

      {popover && (draftAt || selected) ? (
        <View
          style={[styles.popover, { left: popover.left, top: popover.top, zIndex: PIN_POPOVER_Z, backgroundColor: panel, borderColor: night ? "#780000" : colors.line }]}
          testID={draftAt ? "live-pin-compose" : "live-pin-note"}
        >
          {draftAt ? (
            <>
              <Text style={[styles.popoverKicker, { color: muted }]}>Pin note · {PIN_NOTE_MAX} max</Text>
              <TextInput
                value={draft}
                onChangeText={setDraft}
                maxLength={PIN_NOTE_MAX}
                placeholder="Faint galaxy right here!"
                placeholderTextColor={muted}
                style={[styles.input, { color: ink, borderColor: night ? "#780000" : colors.line }]}
                testID="live-pin-note-input"
              />
              <View style={styles.row}>
                <Pressable onPress={() => { setDraftAt(null); setDropMode(false); }} testID="live-pin-cancel">
                  <Text style={{ color: muted, fontFamily: font.sb }}>Cancel</Text>
                </Pressable>
                <Pressable onPress={() => { void submit(); }} testID="live-pin-save">
                  <Text style={{ color: ink, fontFamily: font.b }}>Drop pin</Text>
                </Pressable>
              </View>
            </>
          ) : selected ? (
            <>
              <Text style={[styles.popoverKicker, { color: muted }]}>{selected.author || "Member"}</Text>
              <Text style={[styles.note, { color: ink }]} testID="live-pin-note-text">{selected.note}</Text>
              {!readOnly && (selected.can_delete || selected.mine || canModerate) ? (
                <Pressable onPress={() => { void remove(selected); }} testID="live-pin-delete">
                  <Text style={{ color: night ? "#ff2414" : colors.err, fontFamily: font.sb }}>Delete pin</Text>
                </Pressable>
              ) : null}
            </>
          ) : null}
        </View>
      ) : null}

      {error && !compact ? <Text style={[styles.error, { color: night ? "#ff2414" : colors.err }]} testID="live-pins-error">{error}</Text> : null}
    </View>
  );
}

const styles = themedSheet(() => ({
  wrap: { ...StyleSheet.absoluteFill, zIndex: 12 },
  toolbar: { position: "absolute", top: 58, right: 12, flexDirection: "row", gap: 8, zIndex: 22 },
  chip: { height: 28, borderRadius: 14, paddingHorizontal: 10, justifyContent: "center", backgroundColor: "rgba(8,12,22,0.88)", borderWidth: 1, borderColor: "rgba(255,255,255,0.18)" },
  chipOn: { borderColor: colors.pri },
  chipNight: { backgroundColor: "rgba(16,0,0,0.82)", borderColor: "#780000" },
  chipText: { fontFamily: font.sb, fontSize: 12, color: "#F5F5F7" },
  marker: { position: "absolute", width: 18, height: 18, borderRadius: 9, borderWidth: 2, alignItems: "center", justifyContent: "center", backgroundColor: "rgba(0,0,0,0.35)", zIndex: 14 },
  markerDot: { width: 8, height: 8, borderRadius: 4 },
  callout: { position: "absolute", left: 20, top: -8, minWidth: 120, maxWidth: 180, paddingHorizontal: 8, paddingVertical: 6, borderRadius: 10, backgroundColor: "rgba(8,12,22,0.92)", borderWidth: 1, borderColor: "rgba(255,255,255,0.14)" },
  calloutNight: { backgroundColor: "rgba(16,0,0,0.94)", borderColor: "#780000" },
  calloutText: { fontFamily: font.sb, fontSize: 12 },
  popover: { position: "absolute", width: 220, padding: 10, borderRadius: 12, borderWidth: 1, gap: 8 },
  popoverKicker: { fontFamily: font.sb, fontSize: 11 },
  input: { borderWidth: 1, borderRadius: 8, paddingHorizontal: 8, paddingVertical: 6, fontFamily: font.r, fontSize: 13 },
  row: { flexDirection: "row", justifyContent: "space-between" },
  note: { fontFamily: font.r, fontSize: 13, lineHeight: 18 },
  error: { position: "absolute", left: 10, bottom: 10, fontFamily: font.r, fontSize: 12 },
}));
