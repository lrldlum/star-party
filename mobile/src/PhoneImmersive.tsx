// Phone Live View — Template B: full-bleed stack, floating HUD, 3-detent swipe-up sheet.
import { useMemo, useRef, useState, type ReactNode } from "react";
import { PanResponder, Pressable, Share, StyleSheet, Text, View, useWindowDimensions } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useRouter } from "expo-router";
import { CrossfadeStackImage } from "./CrossfadeStackImage";
import { LiveTabs } from "./DashboardPanel";
import { Frost, Hairline } from "./appleMusic";
import { hitSlopFor, LIVE_HUD_INSET, phone, tabular } from "./phoneTokens";
import { font } from "./theme";
import { RejectedFramesList } from "./RejectedFrames";
import type { RejectionNotice } from "./rejectReasons";
import type { PartyMemberInfo } from "./parties";
import { AppearanceToggle } from "./Appearance";
import { Icon } from "./v5/ui";
import { themedSheet } from "./themedStyles";

type InspectTab = "rigs" | "calibration" | "chat";
type Detent = "collapsed" | "half" | "expanded";

export function PhoneImmersive({
  imageUrl, target, liveTime, integration, chat, expanded = false, onExpandedChange, tab = "frames", onTabChange, rejected,
  members = [], subCount, onOpenTools, onOpenCalibration, calibrationLine, onShare,
}: {
  imageUrl?: string | null;
  target: string;
  liveTime: string;
  integration: string;
  chat: ReactNode;
  rejected?: RejectionNotice[];
  expanded?: boolean;
  onExpandedChange?: (open: boolean) => void;
  tab?: "dashboard" | "frames" | "timeline";
  onTabChange?: (tab: "dashboard" | "frames" | "timeline") => void;
  members?: PartyMemberInfo[];
  subCount?: number;
  onOpenTools?: () => void;
  onOpenCalibration?: () => void;
  calibrationLine?: string;
  onShare?: () => void;
}) {
  const ins = useSafeAreaInsets();
  const win = useWindowDimensions();
  const router = useRouter();
  const [mode, setMode] = useState<"fit" | "native" | "zoom">("fit");
  const [scale, setScale] = useState(1);
  const [inspect, setInspect] = useState<InspectTab>(expanded ? "chat" : "rigs");
  const [detent, setDetent] = useState<Detent>(expanded ? "half" : "collapsed");
  const shown = mode === "native" ? 1 : scale;
  const collapsedH = 120;
  const halfH = Math.round(win.height * 0.44);
  const expandedH = Math.max(halfH, win.height - ins.top - 8);
  const sheetH = detent === "collapsed" ? collapsedH : detent === "half" ? halfH : expandedH;
  const startY = useRef(0);

  function zoomBy(factor: number) {
    setMode("zoom");
    setScale((value) => Math.max(1, Math.min(8, Number((value * factor).toFixed(2)))));
  }
  function applyDetent(next: Detent) {
    setDetent(next);
    onExpandedChange?.(next !== "collapsed" && inspect === "chat");
  }
  const pan = useMemo(() => PanResponder.create({
    onMoveShouldSetPanResponder: (_, g) => Math.abs(g.dy) > 6,
    onPanResponderGrant: (_, g) => { startY.current = g.y0; },
    onPanResponderRelease: (_, g) => {
      if (g.dy < -36) applyDetent(detent === "collapsed" ? "half" : "expanded");
      else if (g.dy > 36) applyDetent(detent === "expanded" ? "half" : "collapsed");
    },
  }), [detent, inspect]);

  return (
    <View style={styles.screen} testID="phone-immersive">
      <View style={styles.stage}>
        {imageUrl ? (
          <CrossfadeStackImage
            uri={imageUrl}
            resizeMode="cover"
            style={{ width: "100%", height: "100%", transform: [{ scale: shown }] }}
            testID="phone-immersive-image"
          />
        ) : (
          <Text style={styles.wait}>Waiting for the first preview.</Text>
        )}
        <View pointerEvents="none" style={styles.scrim} />
      </View>

      <View style={[styles.topHud, { top: ins.top + 8, left: LIVE_HUD_INSET, right: LIVE_HUD_INSET }]}>
        <Pressable
          onPress={() => (router.canGoBack() ? router.back() : router.replace("/party"))}
          style={styles.backPill}
          hitSlop={hitSlopFor(34, "ios")}
          accessibilityRole="button"
          accessibilityLabel="Back"
          testID="header-back"
        >
          <Icon name="back" size={16} color={phone.ink} />
          <Text style={styles.backText}>Back</Text>
        </Pressable>
        <View style={styles.livePill} testID="live-badge">
          <View style={styles.liveDot} />
          <Text style={styles.liveText}>LIVE</Text>
        </View>
        <View style={{ flex: 1 }} />
        <View style={styles.circle}><AppearanceToggle compact /></View>
        <Pressable
          onPress={() => { if (onShare) onShare(); else void Share.share({ message: target }).catch(() => {}); }}
          style={styles.circle}
          hitSlop={hitSlopFor(34, "ios")}
          accessibilityRole="button"
          accessibilityLabel="Share"
          testID="live-share"
        >
          <Icon name="share" size={16} color={phone.ink} />
        </Pressable>
        {onOpenTools ? (
          <Pressable onPress={onOpenTools} style={styles.circle} accessibilityRole="button" accessibilityLabel="Party tools" testID="party-tools-btn">
            <Text style={styles.hudBtnText}>•••</Text>
          </Pressable>
        ) : null}
      </View>

      <Frost tone="hud" style={[styles.stretch, { bottom: sheetH + 10 }]}>
        <Pressable onPress={() => { setMode("fit"); setScale(1); }} style={styles.stretchBtn}><Text style={styles.stretchText}>Fit</Text></Pressable>
        <Pressable onPress={() => { setMode("native"); setScale(1); }} style={styles.stretchBtn}><Text style={styles.stretchText}>1:1</Text></Pressable>
        <Pressable onPress={() => zoomBy(1.25)} style={styles.stretchBtn}><Text style={styles.stretchText}>+</Text></Pressable>
        <Pressable onPress={() => zoomBy(0.8)} style={styles.stretchBtn}><Text style={styles.stretchText}>−</Text></Pressable>
        <Text style={[styles.stretchMeta, tabular]} numberOfLines={1}>{target} · {liveTime} · {integration}{subCount != null ? ` · ${subCount}` : ""}</Text>
      </Frost>

      <Frost tone="sheet" style={[styles.sheet, { height: sheetH, paddingBottom: Math.max(10, ins.bottom) }]}>
        <View {...pan.panHandlers}>
          <Pressable onPress={() => applyDetent(detent === "collapsed" ? "half" : detent === "half" ? "expanded" : "collapsed")} style={styles.grabHit} accessibilityRole="button" testID="live-chat-expand">
            <View style={styles.grabber} />
          </Pressable>
        </View>
        <View style={styles.seg}>
          {(["rigs", "calibration", "chat"] as const).map((key) => (
            <Pressable key={key} onPress={() => { setInspect(key); if (detent === "collapsed") applyDetent("half"); onExpandedChange?.(key === "chat"); }} style={[styles.segBtn, inspect === key && styles.segOn]} accessibilityRole="tab" accessibilityState={{ selected: inspect === key }}>
              <Text style={[styles.segText, inspect === key && styles.segTextOn]}>{key === "rigs" ? "Rigs" : key === "calibration" ? "Calibration" : "Chat"}</Text>
            </Pressable>
          ))}
        </View>
        <View style={styles.calStrip}>
          <Text style={styles.calStripText} numberOfLines={1}>{calibrationLine || "Calibration · flats, darks, bias, dark flats"}</Text>
        </View>
        <Hairline />
        {inspect === "rigs" ? (
          <View style={styles.panel} testID="phone-rigs">
            {members.length === 0 ? <Text style={styles.sub}>No rigs have joined yet.</Text> : members.map((m, i) => (
              <View key={m.id} style={[styles.rigRow, i < members.length - 1 && styles.rigSep]}>
                <View style={[styles.shoot, { backgroundColor: m.shooting ? phone.liveAlt : phone.muted }]} />
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={styles.rigName} numberOfLines={1}>{m.display_name}</Text>
                  <Text style={styles.sub} numberOfLines={1}>{m.rig?.camera || m.role || (m.is_host ? "Host" : "Member")}</Text>
                </View>
                <Text style={[styles.sub, tabular]}>{m.shooting ? "Live" : "Idle"}</Text>
              </View>
            ))}
          </View>
        ) : null}
        {inspect === "calibration" ? (
          <View style={styles.panel} testID="phone-calibration">
            <Text style={styles.rigName}>Calibration</Text>
            <Text style={styles.sub}>{calibrationLine || "Flats, darks, bias, and dark flats for this party."}</Text>
            {onOpenCalibration ? (
              <Pressable onPress={onOpenCalibration} style={styles.calBtn} testID="live-cal-btn" accessibilityRole="button">
                <Text style={styles.calBtnText}>Calibration</Text>
              </Pressable>
            ) : null}
          </View>
        ) : null}
        {inspect === "chat" ? (
          <View style={{ flex: 1, minHeight: 280 }} testID="phone-chat">{chat}</View>
        ) : null}
        <RejectedFramesList rows={rejected} />
        <LiveTabs tab={tab} onChange={(next) => onTabChange?.(next)} />
      </Frost>
    </View>
  );
}

const styles = themedSheet(() => ({
  screen: { flex: 1, height: "100%", backgroundColor: phone.liveCanvas },
  stage: { ...StyleSheet.absoluteFill, overflow: "hidden" },
  wait: { color: "#F5F5F7", textAlign: "center", fontFamily: font.r, fontSize: 16, marginTop: 80 },
  scrim: { position: "absolute", top: 0, left: 0, right: 0, height: 140, backgroundColor: phone.scrim },
  topHud: { position: "absolute", flexDirection: "row", alignItems: "center", gap: 8 },
  backPill: { height: 34, borderRadius: 17, paddingHorizontal: 10, backgroundColor: phone.hud, flexDirection: "row", alignItems: "center", gap: 4 },
  backText: { color: phone.ink, fontFamily: font.sb, fontSize: 13 },
  livePill: { height: 28, borderRadius: 14, paddingHorizontal: 10, backgroundColor: phone.hud, flexDirection: "row", alignItems: "center", gap: 6 },
  liveDot: { width: 7, height: 7, borderRadius: 4, backgroundColor: phone.liveAlt },
  liveText: { color: phone.ink, fontFamily: font.b, fontSize: 11, letterSpacing: 0.6 },
  circle: { width: 34, height: 34, borderRadius: 17, backgroundColor: phone.hud, alignItems: "center", justifyContent: "center", overflow: "hidden" },
  hudBtnText: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
  stretch: { position: "absolute", alignSelf: "center", left: 48, right: 48, height: 34, borderRadius: 17, flexDirection: "row", alignItems: "center", paddingHorizontal: 8, gap: 4 },
  stretchBtn: { minWidth: 28, height: 28, alignItems: "center", justifyContent: "center" },
  stretchText: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
  stretchMeta: { flex: 1, color: phone.muted, fontFamily: font.r, fontSize: 11, textAlign: "right" },
  sheet: {
    position: "absolute", left: 0, right: 0, bottom: 0,
    borderTopLeftRadius: 26, borderTopRightRadius: 26, paddingHorizontal: 16, paddingTop: 6,
  },
  grabHit: { alignItems: "center", paddingVertical: 6 },
  grabber: { width: 36, height: 4, borderRadius: 2, backgroundColor: phone.grabber },
  seg: { flexDirection: "row", backgroundColor: phone.selected, borderRadius: 10, padding: 3, marginBottom: 8 },
  segBtn: { flex: 1, height: 30, borderRadius: 8, alignItems: "center", justifyContent: "center" },
  segOn: { backgroundColor: phone.surface },
  segText: { color: phone.muted, fontFamily: font.sb, fontSize: 13 },
  segTextOn: { color: phone.ink },
  calStrip: { minHeight: 28, justifyContent: "center", borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: phone.hair, marginBottom: 6 },
  calStripText: { color: phone.muted, fontFamily: font.r, fontSize: 12 },
  panel: { paddingVertical: 4, flexGrow: 1 },
  rigRow: { flexDirection: "row", alignItems: "center", gap: 10, minHeight: 42, paddingVertical: 4 },
  rigSep: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: phone.hair },
  shoot: { width: 8, height: 8, borderRadius: 4 },
  rigName: { color: phone.ink, fontFamily: font.sb, fontSize: 15 },
  sub: { color: phone.muted, fontFamily: font.r, fontSize: 12 },
  calBtn: { marginTop: 10, height: 30, borderRadius: 15, backgroundColor: phone.amber, alignSelf: "flex-start", paddingHorizontal: 14, justifyContent: "center" },
  calBtnText: { color: phone.amberInk, fontFamily: font.b, fontSize: 13 },
}));
