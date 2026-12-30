import { useEffect, useState } from "react";
import { measureLiveSafeZone } from "./liveSafeZone";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { colors, font } from "./theme";
import {
  ARRIVAL_TOAST_Z,
  ensureArrivalTokens,
  formatArrivalLead,
  formatExposureSeconds,
  type ArrivalToast as ToastModel,
} from "./subArrival";
import { useNightMode } from "./NightMode";
import { themedSheet } from "./themedStyles";

function toastLead(toast: ToastModel): string {
  return formatArrivalLead(toast.latest, toast.count);
}

function toastDelta(toast: ToastModel): string | null {
  return formatExposureSeconds(toast.latest?.exposure_s ?? null);
}

export function SubArrivalToast({ toast }: { toast: ToastModel | null }) {
  const { night } = useNightMode();
  useEffect(() => { ensureArrivalTokens(); }, []);
  if (!toast) return null;
  const lead = toastLead(toast);
  const delta = toastDelta(toast);
  if (Platform.OS === "web") {
    return (
      <div className="sp-arrival-toast" data-testid="sub-arrival-toast" role="status" aria-live="polite" aria-label={toast.text}>
        <span className="sp-arrival-dot" aria-hidden="true" />
        <span>{lead}</span>
        {delta ? <span className="sp-arrival-delta">{delta}</span> : null}
      </div>
    );
  }
  return (
    <View pointerEvents="none" style={[styles.toast, night && styles.toastNight]} testID="sub-arrival-toast">
      <View style={[styles.dot, night && styles.dotNight]} />
      <Text style={[styles.text, night && styles.textNight]} numberOfLines={1}>{lead}</Text>
      {delta ? <Text style={[styles.delta, night && styles.textNight]}>{delta}</Text> : null}
    </View>
  );
}

export function SubArrivalMuteToggle({ muted, onMuted, inline = false }: { muted: boolean; onMuted: (muted: boolean) => void; inline?: boolean }) {
  const { night } = useNightMode();
  const [safe, setSafe] = useState({ top: 96, right: 12 });
  useEffect(() => { ensureArrivalTokens(); }, []);
  useEffect(() => {
    if (inline || Platform.OS !== "web") return;
    const place = () => {
      const zone = measureLiveSafeZone(document.querySelector("[data-testid=live-pins-overlay]") || document.querySelector("[data-testid=live-stage]"));
      const pins = document.querySelector("[data-testid=live-pins-toolbar]")?.getBoundingClientRect();
      setSafe({
        top: pins ? Math.round(pins.bottom + 8) : zone.top + 36,
        right: zone.right,
      });
    };
    place();
    const timer = window.setInterval(place, 300);
    window.addEventListener("resize", place);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("resize", place);
    };
  }, [inline]);
  const label = muted ? "Sub toasts off" : "Sub toasts on";
  if (inline) {
    return (
      <Pressable
        onPress={() => onMuted(!muted)}
        style={styles.muteInline}
        testID="sub-arrival-mute"
        accessibilityRole="switch"
        accessibilityState={{ checked: !muted }}
        accessibilityLabel={label}
      >
        <Text style={styles.muteText} numberOfLines={1}>{label}</Text>
      </Pressable>
    );
  }
  if (Platform.OS === "web") {
    return (
      <button
        type="button"
        className="sp-arrival-mute"
        data-testid="sub-arrival-mute"
        aria-pressed={muted}
        onClick={() => onMuted(!muted)}
        style={{ top: safe.top, right: safe.right }}
      >
        {label}
      </button>
    );
  }
  return (
    <Pressable
      onPress={() => onMuted(!muted)}
      style={[styles.mute, night && styles.toastNight]}
      testID="sub-arrival-mute"
      accessibilityRole="switch"
      accessibilityState={{ checked: !muted }}
      accessibilityLabel={label}
    >
      <Text style={[styles.muteText, night && styles.textNight]}>{label}</Text>
    </Pressable>
  );
}

export function SubArrivalHost({
  toast, muted, onMuted, showMute = true,
}: {
  toast: ToastModel | null;
  muted: boolean;
  onMuted: (muted: boolean) => void;
  showMute?: boolean;
}) {
  return (
    <>
      <SubArrivalToast toast={toast} />
      {showMute ? <SubArrivalMuteToggle muted={muted} onMuted={onMuted} /> : null}
    </>
  );
}

const styles = themedSheet(() => ({
  toast: {
    position: "absolute",
    top: 72,
    alignSelf: "center",
    zIndex: ARRIVAL_TOAST_Z,
    maxWidth: "86%",
    height: 32,
    paddingHorizontal: 13,
    borderRadius: 16,
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    backgroundColor: colors.hud,
    shadowColor: "#000",
    shadowOpacity: 0.32,
    shadowRadius: 14,
    shadowOffset: { width: 0, height: 8 },
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.hair,
  },
  toastNight: {
    backgroundColor: "rgba(18,0,0,0.72)",
    borderColor: "rgba(255,0,0,0.22)",
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: 4,
    backgroundColor: "#30D158",
  },
  dotNight: { backgroundColor: "#FF0000" },
  text: {
    color: colors.ink,
    fontFamily: font.sb,
    fontSize: 12,
    fontVariant: ["tabular-nums"],
  },
  delta: {
    color: colors.pri,
    fontFamily: font.sb,
    fontSize: 12,
    fontVariant: ["tabular-nums"],
  },
  textNight: { color: "#FF0000" },
  mute: {
    position: "absolute",
    top: 112,
    right: 12,
    zIndex: 21,
    height: 32,
    paddingHorizontal: 11,
    borderRadius: 16,
    justifyContent: "center",
    backgroundColor: colors.hud,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.hair,
  },
  muteText: {
    color: colors.ink2,
    fontFamily: font.sb,
    fontSize: 11,
  },
  muteInline: {
    minHeight: 22,
    alignSelf: "flex-start",
    paddingHorizontal: 8,
    borderRadius: 11,
    justifyContent: "center",
    backgroundColor: colors.surf,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.line,
  },
}));
