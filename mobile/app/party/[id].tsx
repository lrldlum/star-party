// v5 Livestream Live View (GDL_HANDOFF_SPEC §A): the zoomable live stack + live chat, nothing else on screen.
// Portrait: full-bleed image on top (54 %, 47.5 % on the SE) with a floating 44 pt glass top bar, chat below.
// Landscape: image left (~62 %), 320 pt chat sidebar right (incl. the right safe inset), collapsible.
// QA P2-M1: orientation comes from the WINDOW and is latched while the keyboard is open; in portrait the image
// shrinks instead, so the chat, the composer and Send always stay visible.
// Zero-desync: every (re)connect / foreground return / 3 s tick re-reads the authoritative party; replies are applied
// in order (partySync.ts), members events replace the member list atomically, the preview never goes backwards.
// Secondary controls (upload status, watch, rigs, invite, rename, change target, leaderboard, master tabs, sky,
// members, Join/Leave/Sign in) live in the ⋯ Tools sheet. Phase 2 features are not shown.
import { activateKeepAwakeAsync, deactivateKeepAwake } from "expo-keep-awake";
import { Stack, useLocalSearchParams, useNavigation, useRouter } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  AppState, Image, Keyboard, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, Share, StyleSheet, Text, TextInput,
  useWindowDimensions, View,
} from "react-native";
import Animated, { useAnimatedStyle, useSharedValue, withTiming } from "react-native-reanimated";
import { api, getServer, getToken, isSameOriginWeb } from "../../src/api";
import { asiair, useAsiair } from "../../src/asiair/rn/controller";
import { BackButton } from "../../src/BackButton";
import { WatchCard } from "../../src/LivePreview";
import { computeLiveStageLayout, desktopPhoneSize, FRAMES_FILL_LAYOUT, framesWindowSize, frameStageHeight, guestWatchLine, inviteTurnedOff, liveMetaParts, membersLabel, resolveIsLandscape, shortNightLabel } from "../../src/liveLayout";
import { changePartyTarget, joinParty, leaveParty, renameParty, type PartyMemberInfo } from "../../src/parties";
import { PartyChat } from "../../src/PartyChat";
import { cleanName, displayName, inviteText, nameError, NAME_MAX } from "../../src/partyName";
import { SPECTATOR_REVOKE, SPECTATOR_SHARE, spectatorShareMessage, spectatorWatchUrl, type SpectatorLinkStatus } from "../../src/spectatorLink";
import { WalkupQrNative } from "../../src/WalkupQrNative";
import { WALKUP_QR_LABEL, walkupWatchUrl } from "../../src/walkupQr";
import { useNightMode } from "../../src/NightMode";
import { PartyLifecycle } from "../../src/PartyLifecycle";
import { StackLookPanel } from "../../src/StackLookPanel";
import { partyAfterLifecycle, partyPhase, showLivePill } from "../../src/partyUtils";
import { createReload, shouldPoll } from "../../src/livePoll";
import { isRoomOpen, reconnectNow, subscribeParty } from "../../src/partySocket";
import { isDesktopHostShell, isMobile2pParty } from "../../src/hosting";
import { MobileHostGuide } from "../../src/MobileHostGuide";
import { DesktopContentFrame } from "../../src/DesktopFrame";
import { StarboardLive } from "../../src/StarboardLive";
import { webProfileName } from "../../src/storage/webProfile";
import { applyMembersEvent, applyPartyResponse, applyTargetEvent, beginFetch, initialRoom, viewerDropped, type RoomState } from "../../src/partySync";
import { RECONNECTING_SHORT, RECONNECTING_TEXT, useReconnecting } from "../../src/ReconnectBanner";
import { joinRig, type Rig } from "../../src/rigs";
import { TargetSearch } from "../../src/TargetSearch";
import { RoomList } from "../../src/RoomList";
import { demoteBody, failoverBanner, promoteBody } from "../../src/cohost";
import { darkSkyLiveUrl } from "../../src/skyBrightness";
import { RigAvatar } from "../../src/RigAvatar";
import { colors, font, glassCard, glassPill, motion, type } from "../../src/theme";
import { UploadStrip } from "../../src/UploadBanner";
import { Icon, ListRow, LiveBadge, PrimaryButton, useBottomPad } from "../../src/v5/ui";
import { DashboardPanel, LiveTabs } from "../../src/DashboardPanel";
import { PhoneImmersive } from "../../src/PhoneImmersive";
import { PhoneTimeline } from "../../src/PhoneTimeline";
import type { TimelinePayload } from "../../src/starboard/ContributorTimeline";
import { CanvasTintToggle } from "../../src/NightMode";
import { SubArrivalMuteToggle } from "../../src/SubArrivalToast";
import { dashboardState, liveTimeLabel, plural, type TelemetryPayload } from "../../src/dashboardModel";
import { formatExposureHours } from "../../src/plainLanguage";
import { usePlainLanguage } from "../../src/usePlainLanguage";
import { ZoomableLiveImage } from "../../src/ZoomableLiveImage";
import { useSubArrivalMoments } from "../../src/useSubArrivalMoments";
import { SubArrivalHost } from "../../src/SubArrivalToast";
import { CalibrationProgress } from "../../src/CalibrationProgress";
import { CalibrationSheet, type CalStart } from "../../src/CalibrationSheet";
import { LiveCalibrationPicker } from "../../src/LiveCalibrationPicker";
import type { CalibrationKind } from "../../src/asiair/names";
import { PartyCalibrationCard } from "../../src/PartyCalibration";
import { calibrationBadges, recalibrationOffer, savedPickBadges, skippedCalibrationLines, skippedKinds } from "../../src/calibrationStatus";
import { calibrationEndpoint } from "../../src/calibrationSelection";
import { leaderboardRowText, myBoardRow } from "../../src/partyFeatures";
import { CompareSlider } from "../../src/CompareSlider";
import { LiveCompareLayer } from "../../src/LiveCompareLayer";
import { KIND_PLURAL, type CalKind } from "../../src/partyFeatures";
import { ContributeBanner, CollectImagesHowto } from "../../src/ContributeBanner";
import { COLLECT_IMAGES_LABEL, contributeWarning, partyHasMemberSubs, rigIsConnected } from "../../src/partyContribute";
import { UncalibratedBadge, UncalibratedHelp } from "../../src/UncalibratedHelp";
import { showsUncalibratedBadge } from "../../src/uncalibratedCopy";
import { TheaterSession } from "../../src/TheaterSession";
import { themedSheet } from "../../src/themedStyles";
import { AppearanceToggle, useAppearance } from "../../src/Appearance";
import { LIVE_CANVAS, statusBarStyle } from "../../src/appearancePref";
import { phoneHudPad } from "../../src/phoneRail";
import { usePhoneInsets } from "../../src/PhoneTabBar";
import { loadLiveForecast } from "../../src/skyForecast";
import { TabErrorBoundary } from "../../src/TabErrorBoundary";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "../../src/modalOrientations";

const POLL_MS = 3000;

function useKeyboard() {
  const [h, setH] = useState(0);
  useEffect(() => {
    if (Platform.OS === "web") return;
    const show = Keyboard.addListener(Platform.OS === "ios" ? "keyboardWillShow" : "keyboardDidShow", (e) => setH(e.endCoordinates?.height ?? 0));
    const hide = Keyboard.addListener(Platform.OS === "ios" ? "keyboardWillHide" : "keyboardDidHide", () => setH(0));
    return () => { show.remove(); hide.remove(); };
  }, []);
  return h;
}

export default function PartyRoom() {
  const params = useLocalSearchParams<{ id: string }>();
  // Web, including mobile browsers and narrow panes, uses the Observatory Glass live shell.
  // Native phones keep PhonePartyRoom / PhoneImmersive. The web bundle still includes the
  // phone room so the desktop-window phone layout markers stay in the shipped script.
  const phoneRoom = Platform.OS !== "web" || isSameOriginWeb() || isDesktopHostShell() ? null : <PhonePartyRoom />;
  if (!phoneRoom && (Platform.OS === "web" || isSameOriginWeb() || isDesktopHostShell())) {
    const live = <StarboardLive partyId={String(params.id || "")} />;
    return <><Stack.Screen options={{ headerShown: false }} />{isDesktopHostShell() ? <DesktopContentFrame>{live}</DesktopContentFrame> : live}</>;
  }
  return <TabErrorBoundary name="Live">{phoneRoom ?? <PhonePartyRoom />}</TabErrorBoundary>;
}

function PhonePartyRoom() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const navigation = useNavigation();
  const win = useWindowDimensions();
  const ins = usePhoneInsets();
  const bpad = useBottomPad();
  const asiairState = useAsiair();
  const reconnecting = useReconnecting();
  const { resolved } = useAppearance();
  const statusBar = statusBarStyle(resolved, false);

  const roomRef = useRef<RoomState>(initialRoom());
  const [room, setRoom] = useState<RoomState>(roomRef.current);
  const data = room.data;
  const [error, setError] = useState("");
  const [server, setServerUrl] = useState("");
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [rigId, setRigId] = useState<number | null>(null);
  const [toolsOpen, setToolsOpen] = useState(false);
  const [spectatorOn, setSpectatorOn] = useState(false);
  const [qrOpen, setQrOpen] = useState(false);
  const [qrUrl, setQrUrl] = useState("");
  const [qrRevoked, setQrRevoked] = useState(false);
  const [qrFull, setQrFull] = useState(false);
  const nightMode = useNightMode();
  const [panel, setPanel] = useState<null | "rename" | "target" | "histogram">(null);
  const [liveTab, setLiveTab] = useState<"dashboard" | "frames" | "timeline">("dashboard");
  const [inspectTab, setInspectTab] = useState<"rigs" | "calibration" | "chat">("rigs");
  const [lookStretch, setLookStretch] = useState(1);
  const [lookBlack, setLookBlack] = useState(0);
  const [lookSat, setLookSat] = useState(1.15);
  const [lookFit, setLookFit] = useState<"fit" | "1:1">("fit");
  const [lookAuto, setLookAuto] = useState(true);
  const [liveBortle, setLiveBortle] = useState<string>("—");
  useEffect(() => {
    let stop = false;
    void api("/api/me").then((me) => loadLiveForecast({ user: me?.user })).then((live) => { if (!stop && live.bortle !== "—") setLiveBortle(live.bortle); }).catch(() => {
      void loadLiveForecast().then((live) => { if (!stop && live.bortle !== "—") setLiveBortle(live.bortle); }).catch(() => {});
    });
    return () => { stop = true; };
  }, [id]);
  const [telemetry, setTelemetry] = useState<TelemetryPayload | null>(null);
  const [timeline, setTimeline] = useState<TimelinePayload | null>(null);
  const [timelineLoading, setTimelineLoading] = useState(false);
  const [changeBusy, setChangeBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [renaming, setRenaming] = useState("");
  const [membershipBusy, setMembershipBusy] = useState(false);
  const [meId, setMeId] = useState<number | null>(null);
  const [meDetail, setMeDetail] = useState("");
  const [meChecked, setMeChecked] = useState(false);
  const [profileSubCount, setProfileSubCount] = useState<number | null>(null);
  const refreshMe = useCallback(() => {
    api("/api/me").then((m) => {
      setMeId(m?.user?.id ?? null);
      setProfileSubCount(typeof m?.stats?.sub_count === "number" ? m.stats.sub_count : 0);
      setMeDetail("");
    }).catch((err) => {
      setMeDetail(err instanceof Error ? err.message : "");
    }).finally(() => setMeChecked(true));
  }, []);
  useEffect(() => { refreshMe(); }, [refreshMe]);
  // The party poll is public, so a kicked guest only learns the reason from their own /api/me.
  useEffect(() => {
    if (data?.party?.viewer_signed_in === false) refreshMe();
  }, [data?.party?.viewer_signed_in, refreshMe]);
  const [boardOpen, setBoardOpen] = useState(false);
  const [chatCollapsed, setChatCollapsed] = useState(true);
  const [chromeHidden, setChromeHidden] = useState(false);
  const [composerFocused, setComposerFocused] = useState(false);
  const arrival = useSubArrivalMoments(data?.party?.stack ?? null, telemetry, id);
  const kbH = useKeyboard();
  // Live calibration (SPEC §2.1, screens 11-15)
  const [calOpen, setCalOpen] = useState(false);
  const [calPickKind, setCalPickKind] = useState<CalibrationKind | null>(null);
  const [calRun, setCalRun] = useState<null | (CalStart & { version: number | null; at: number })>(null);
  const [myStack, setMyStack] = useState<any>(null);
  const [compareOn, setCompareOn] = useState(false);
  const [myBoard, setMyBoard] = useState<{ rank: number; points: number } | null>(null);
  const [savedKinds, setSavedKinds] = useState<string[]>([]);
  const [uncalOpen, setUncalOpen] = useState(false);
  const spectatorRole = data?.party?.my_role || (data?.party?.is_host ? "host" : null);
  const plain = usePlainLanguage(spectatorRole);

  const zoomScale = useSharedValue(1);
  const chromeSV = useSharedValue(1);
  useEffect(() => { chromeSV.value = chromeHidden ? 0 : 1; }, [chromeHidden]);
  const barStyle = useAnimatedStyle(() => ({
    opacity: withTiming(chromeSV.value === 0 ? 0 : zoomScale.value > 1.05 ? 0.42 : 1, { duration: motion.short }),
  }));

  const watchActive = asiairState.watch?.status === "watching" && asiairState.watch.partyId === String(id);
  // Keep the screen awake while watching for new ASIAIR subs even when WatchCard is inside the Tools sheet.
  useEffect(() => {
    if (!watchActive) return;
    try { activateKeepAwakeAsync("star-party-watch").catch(() => {}); } catch { /* unavailable */ }
    return () => { try { deactivateKeepAwake("star-party-watch").catch?.(() => {}); } catch { /* unavailable */ } };
  }, [watchActive]);

  const mobileHostSession = isMobile2pParty(data?.party);
  // Mobile Host (2-Person): keep the phone awake for the whole session so ingest and preview stay in sync.
  useEffect(() => {
    if (!mobileHostSession) return;
    try { activateKeepAwakeAsync("star-party-mobile-host").catch(() => {}); } catch { /* unavailable */ }
    return () => { try { deactivateKeepAwake("star-party-mobile-host").catch?.(() => {}); } catch { /* unavailable */ } };
  }, [mobileHostSession]);

  // Inline error: a toast line in the title pill for 6 s, never a row that pushes the stage.
  useEffect(() => {
    if (!error || /turned off/i.test(error)) return;
    const t = setTimeout(() => setError(""), 6000);
    return () => clearTimeout(t);
  }, [error]);

  const load = useCallback(async () => {
    const [st, tick] = beginFetch(roomRef.current);
    roomRef.current = st;
    try {
      setServerUrl(await getServer());
      const payload = await api(`/api/parties/${id}`);
      roomRef.current = applyPartyResponse(roomRef.current, tick, payload);
      setRoom(roomRef.current);
      setSpectatorOn(!!payload?.party?.spectator_link?.enabled);
      if (!rigs.length && payload?.party?.viewer_signed_in !== false) api("/api/me/rigs").then((r) => setRigs(r.rigs || [])).catch(() => {});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open the room.");
    }
  }, [id]);

  const isMember = !!data?.party?.is_member;
  useEffect(() => {
    if (!qrOpen || !id) return;
    let stop = false;
    async function syncQr() {
      try {
        const status = await api(`/api/parties/${id}/spectator-link`) as SpectatorLinkStatus;
        if (stop) return;
        if (!status?.enabled) {
          setSpectatorOn(false);
          setQrUrl("");
          setQrRevoked(true);
          return;
        }
        const url = walkupWatchUrl(server || await getServer(), status);
        setSpectatorOn(true);
        setQrUrl(url);
        setQrRevoked(!url);
      } catch { /* keep the last QR until the next poll */ }
    }
    void syncQr();
    const timer = setInterval(() => void syncQr(), 2000);
    return () => { stop = true; clearInterval(timer); };
  }, [qrOpen, id, server]);
  useEffect(() => {
    if (!id) return;
    let stop = false;
    const pull = () => {
      api(`/api/parties/${id}/telemetry`).then((body) => { if (!stop) setTelemetry(body); }).catch(() => {});
    };
    pull();
    const timer = setInterval(pull, 5000);
    return () => { stop = true; clearInterval(timer); };
  }, [id, isMember]);
  useEffect(() => {
    if (!id || liveTab !== "timeline") return undefined;
    let stop = false;
    setTimelineLoading(true);
    const pull = () => {
      api(`/api/parties/${id}/timeline`).then((body) => {
        if (!stop) { setTimeline(body); setTimelineLoading(false); }
      }).catch(() => { if (!stop) setTimelineLoading(false); });
    };
    pull();
    const timer = setInterval(pull, 8000);
    return () => { stop = true; clearInterval(timer); };
  }, [id, liveTab]);
  const reload = useRef(createReload(400)).current;
  useEffect(() => {
    void load();
    const timer = setInterval(() => {
      if (shouldPoll(isRoomOpen(String(id)))) {
        void load();
        refreshMe();
      }
    }, POLL_MS);
    const sub = AppState.addEventListener("change", (st) => {
      if (st === "active") { void load(); reconnectNow(String(id)); }
    });
    return () => { clearInterval(timer); sub.remove(); };
  }, [id, load, refreshMe]);

  useEffect(() => {
    if (!id || !isMember) return undefined;
    let stop = false;
    async function beat() {
      try {
        await api(`/api/parties/${encodeURIComponent(String(id))}/heartbeat`, { method: "POST", body: JSON.stringify({}) });
        await api(`/api/parties/${encodeURIComponent(String(id))}/failover`);
        if (!stop) await load();
        if (!stop && (data?.party?.is_host || data?.party?.my_role === "co-host")) {
          await api(`/api/parties/${encodeURIComponent(String(id))}/replica`);
        }
      } catch { /* the room poll still runs */ }
    }
    void beat();
    const timer = setInterval(() => { if (!stop) void beat(); }, 8000);
    return () => { stop = true; clearInterval(timer); };
  }, [id, isMember, data?.party?.is_host, data?.party?.my_role, load]);

  // Room events (members / stack / party / chat): the socket is members-only, so subscribe once a member.
  useEffect(() => {
    if (!isMember) return;
    const unsubscribe = subscribeParty(String(id), {
      onMessage: (d: any) => {
        if (d?.type === "members" && Array.isArray(d.members)) {
          roomRef.current = applyMembersEvent(roomRef.current, d);
          setRoom(roomRef.current);
          if (viewerDropped(roomRef.current, roomRef.current.data?.viewer_id ?? null)) void load();
          return;
        }
        if (d?.type === "chat" || d?.type === "delete" || d?.type === "pin" || d?.type === "pin_delete") return; // chat and pins merge themselves
        if (d?.type === "party" && d?.event === "target") {
          // QA B4: drop the old stack on screen now (and any in-flight GET from before the change), then re-read.
          roomRef.current = applyTargetEvent(roomRef.current, d);
          setRoom(roomRef.current);
        }
        reload(() => void load()); // stack / master / party / vote: one reload for a burst of events
      },
      onOpen: () => void load(),
    }, { url: getServer, token: getToken, cookieSession: isSameOriginWeb() && !webProfileName() });
    return unsubscribe;
  }, [id, isMember, load]);

  // The engine stack's status for my calibration state (skipped flat darks, raw availability, calib_progress).
  const engineId: string | null = data?.party?.stack?.engine_stack_id ?? null;
  const stackVersion = data?.party?.stack?.stack_version ?? null;
  useEffect(() => {
    if (!engineId || !isMember) return;
    api(`/api/stacks/${engineId}`).then(setMyStack).catch(() => {});
  }, [engineId, isMember, stackVersion, toolsOpen, calRun?.at]);
  // CDS 75b2656 must-fix 4: the Tools-sheet Leaderboard row reads the same board as 11b ("You're #1 · 392 pts"),
  // fetched with the party (not only when the sheet opens) and again on every new stack version.
  useEffect(() => {
    if (!isMember) return;
    api(`/api/parties/${id}/leaderboard`).then((b) => setMyBoard(myBoardRow(b))).catch(() => {});
  }, [toolsOpen, isMember, id, stackVersion]);

  const onZoomedChange = useCallback((z: boolean) => {
    // iOS edge swipe-back is blocked while zoomed (the pan owns the gesture), restored at 1x.
    try { navigation.setOptions({ gestureEnabled: !z }); } catch { /* not in a native stack */ }
  }, [navigation]);

  async function changeTarget(t: { name?: string; ra?: number; dec?: number }) {
    setChangeBusy(true);
    try {
      const r = await changePartyTarget(String(id), t);
      await load();
      setPanel(null);
      setNotice(r.change?.message ?? "");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the target.");
    } finally {
      setChangeBusy(false);
    }
  }

  async function saveName() {
    if (nameError(renaming)) return;
    setChangeBusy(true);
    try {
      await renameParty(String(id), cleanName(renaming));
      setPanel(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not rename the party.");
    } finally {
      setChangeBusy(false);
    }
  }

  async function shareSpectatorLink() {
    try {
      let status = await api(`/api/parties/${id}/spectator-link`) as SpectatorLinkStatus;
      if (!status?.enabled) status = await api(`/api/parties/${id}/spectator-link`, { method: "POST" }) as SpectatorLinkStatus;
      const token = status.token || "";
      const url = status.url || (token ? spectatorWatchUrl(server || await getServer(), token) : "");
      if (!url) throw new Error("Spectator link is unavailable.");
      setSpectatorOn(true);
      await Share.share({ message: spectatorShareMessage(displayName(data?.party || { id }), url), url });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not share the spectator link.");
    }
  }

  async function revokeSpectatorLink() {
    try {
      await api(`/api/parties/${id}/spectator-link`, { method: "DELETE" });
      setSpectatorOn(false);
      setQrUrl("");
      setQrRevoked(true);
      setNotice("Spectator link revoked");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not revoke the spectator link.");
    }
  }

  async function openWalkupQr() {
    try {
      let status = await api(`/api/parties/${id}/spectator-link`) as SpectatorLinkStatus;
      if (!status?.enabled) status = await api(`/api/parties/${id}/spectator-link`, { method: "POST" }) as SpectatorLinkStatus;
      const url = walkupWatchUrl(server || await getServer(), status);
      if (!url) throw new Error("Spectator link is unavailable.");
      setSpectatorOn(true);
      setQrUrl(url);
      setQrRevoked(false);
      setToolsOpen(false);
      setQrOpen(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open the walk-up QR.");
    }
  }

  async function rotateSpectatorLink() {
    try {
      const status = await api(`/api/parties/${id}/spectator-link/rotate`, { method: "POST" }) as SpectatorLinkStatus;
      const url = walkupWatchUrl(server || await getServer(), status);
      setSpectatorOn(!!status?.enabled);
      setQrUrl(url);
      setQrRevoked(!url);
      setNotice("Spectator link rotated");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not rotate the spectator link.");
    }
  }

  async function handleJoin() {
    if (membershipBusy) return;
    setMembershipBusy(true);
    try {
      await joinParty(String(id));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not join this party.");
    } finally {
      setMembershipBusy(false);
    }
  }

  async function handleLeave() {
    if (membershipBusy) return;
    setMembershipBusy(true);
    try {
      await leaveParty(String(id), false);
      setToolsOpen(false);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not leave this party.");
    } finally {
      setMembershipBusy(false);
    }
  }

  const signIn = () => router.push({ pathname: "/login", params: { next: `/party/${id}` } });

  // ---- layout (window-based, keyboard-latched)
  // The desktop window is the same screens as the phone. Same-origin web is otherwise the guest
  // watch layout (a joined phone in a browser). The shell sets window.__STARPARTY_DESKTOP__.
  // The monitor is wider than it is tall, which would otherwise flip Live View into the landscape
  // sidebar and clip the chat, the menu, and the picture inside the phone column.
  const desktopShell = (globalThis as any).__STARPARTY_DESKTOP__ === true
    || (globalThis as any).window?.__STARPARTY_DESKTOP__ === true;
  const frame = liveTab === "frames" && desktopShell
    ? framesWindowSize(win.width, win.height)
    : desktopPhoneSize(win.width, win.height, desktopShell);
  const keyboardOpen = kbH > 0 || (Platform.OS === "web" && composerFocused);
  const orient = useRef<{ isLandscape: boolean; width: number } | null>(null);
  const isLandscape = resolveIsLandscape(frame.width, frame.height, keyboardOpen, orient.current);
  if (!keyboardOpen) orient.current = { isLandscape, width: frame.width };
  const phoneGuest = Platform.OS === "web" && isSameOriginWeb() && !desktopShell;
  const [frameAspect, setFrameAspect] = useState(1.5);
  const updatedAt = data?.party?.stack?.preview_updated_at || "";
  const [watchNow, setWatchNow] = useState(() => Date.now());
  useEffect(() => {
    if (!phoneGuest || !updatedAt) return undefined;
    const timer = setInterval(() => setWatchNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [phoneGuest, updatedAt]);
  const layoutBase = computeLiveStageLayout(frame.width, frame.height, ins, {
    keyboardOpen, keyboardHeight: Platform.OS === "ios" ? kbH : 0, isLandscape, chatCollapsed,
    watch: phoneGuest,
  });
  const topInset = phoneGuest && !layoutBase.isLandscape ? ins.top + 56 : 0;
  const pictureHeight = phoneGuest && !layoutBase.isLandscape
    ? frameStageHeight(layoutBase.imageWidth, frameAspect)
    : layoutBase.imageHeight;
  const stageHeight = pictureHeight + topInset;
  const layout = { ...layoutBase, imageHeight: stageHeight };
  const stageH = useSharedValue(stageHeight);
  useEffect(() => { stageH.value = withTiming(stageHeight, { duration: motion.medium }); }, [stageHeight]);
  const stageStyle = useAnimatedStyle(() => ({ height: stageH.value }));
  const activeRig = joinRig(rigs, rigId);
  useEffect(() => {
    if (!activeRig) { setSavedKinds([]); return; }
    let live = true;
    api(calibrationEndpoint(activeRig)).then((body) => {
      if (!live) return;
      const kinds = [...new Set((body?.selections ?? []).map((row: { kind?: string }) => row.kind).filter((kind: string | undefined): kind is string => !!kind))] as string[];
      setSavedKinds(kinds);
    }).catch(() => { if (live) setSavedKinds([]); });
    return () => { live = false; };
  }, [activeRig]);

  if (!data) {
    return (
        <View style={[styles.screen, { paddingTop: 8, paddingLeft: phoneHudPad(ins.left), paddingRight: phoneHudPad(ins.right) }]}>
        <StatusBar hidden style={statusBar} />
        <View style={styles.loadingBar}>
          <BackButton fallback="/party" variant="pill" />
          <Text style={styles.loadingText} numberOfLines={2}>{reconnecting ? RECONNECTING_TEXT : error || "Opening the room…"}</Text>
        </View>
      </View>
    );
  }

  const party = data.party;
  const stack = party.stack;
  const members: PartyMemberInfo[] = data.members || party.members || [];
  const memberCount = party.member_count ?? members.length;
  const signedIn = party.viewer_signed_in !== false;
  const phase = partyPhase(party);
  const closed = phase === "ended";
  const job = asiairState.job && asiairState.job.partyId === String(id) ? asiairState.job : null;
  const progress = job ? asiairState.progress : null;
  const shortName = displayName(party);

  const me = members.find((m: any) => String(m.id) === String(data.viewer_id));
  const myBoardCount = (data.leaderboard || []).find((row: any) => row.display_name && me?.display_name && row.display_name === me.display_name)?.sub_count ?? null;
  const warning = contributeWarning({
    signedIn,
    isMember,
    spectator: party.my_role === "spectator",
    closed,
    profileSubCount,
    partyHasMySubs: partyHasMemberSubs(me, myBoardCount),
    rigConnected: rigIsConnected(asiairState.phase, watchActive),
  });
  const myRig = me?.rig ?? null;
  const rigFilter = myRig?.filter ?? null;
  const myCal = me?.calibration ?? null;
  const progressEv = myStack?.calib_progress?.[String(data.viewer_id)] ?? null;
  const calEvents = calRun && progressEv && (progressEv.version == null || calRun.version == null || progressEv.version >= calRun.version)
    ? [{ kind: "calib_progress", ...progressEv }] : [];
  if (calEvents.length && progressEv?.phase === "restack") calEvents.unshift({ kind: "calib_progress", phase: "recalibrate", done: progressEv.total, total: progressEv.total });
  const calDone = !!stack?.before_url && (!calRun || progressEv?.phase === "done");
  const calUploaded = calRun ? Math.min(calRun.frames, job && progress ? progress.uploaded : (stack?.calibration_frames?.[calRun.kind] ?? calRun.frames)) : 0;
  const skippedLines = [...skippedCalibrationLines(myStack?.calibration_state, data.viewer_id ?? null),
    ...new Set<string>(myStack?.calibration_warnings ?? [])];
  // Saved picks win over the stack's applied flags, so a rig with picks is not Uncalibrated before the first light.
  const myBadges = savedKinds.length
    ? savedPickBadges(savedKinds)
    : calibrationBadges(myCal, skippedKinds(myStack?.calibration_state, data.viewer_id ?? null));
  // CDS must-fix 6 (design 11): two lines, t1 the rig name (15/600 ink), t2 the badges (11.5 ink3).
  const calBarT1 = job && progress && !progress.done ? `Uploading · ${progress.uploaded} of ${progress.total}` : watchActive ? `Watching ASIAIR · ${asiairState.watch?.found ?? 0} subs sent` : (myRig?.name ?? "Your rig");
  const calBarT2 = myBadges.map((b) => b.label).join(" · ");
  const offer = recalibrationOffer(myStack?.calibration_state, data.viewer_id ?? null);
  const calList = (asiairState as any).calibration ?? {};
  const foundCal: Partial<Record<CalKind, { count: number; exposure?: number; filter?: string | null }>> = {
    flat: { count: calList.flat?.length ?? 0, filter: rigFilter }, dark: { count: calList.dark?.length ?? 0 },
    bias: { count: calList.bias?.length ?? 0 }, darkflat: { count: calList.darkflat?.length ?? 0 },
  };
  async function startCalibration(c: CalStart) {
    setCalOpen(false);
    try { await api(`/api/stacks/${engineId}/calibration/apply_to`, { method: "POST", body: JSON.stringify({ apply_to: c.applyTo, rig: "asiair" }) }); } catch { /* the default re-calibrates */ }
    setCalRun({ ...c, version: stack?.stack_version ?? null, at: Date.now() });
    setCompareOn(false);
    if (Platform.OS !== "web") router.push({ pathname: "/asiair", params: { party: String(id), name: stack ? stack.name : "Star Party stack", rig: String(joinRig(rigs, rigId) ?? ""), cal: c.kind } });
  }

  const openWizard = () => {
    setToolsOpen(false);
    router.push({ pathname: "/asiair", params: { party: String(id), name: stack ? stack.name : "Star Party stack", rig: String(joinRig(rigs, rigId) ?? "") } });
  };
  const openTools = () => { setPanel(null); setToolsOpen(true); };

  const inviteOff = inviteTurnedOff(error) || inviteTurnedOff(meDetail);
  const turnedOffLine = "This invite was turned off. Ask the host for a new QR code.";
  const stamp = stack?.preview_updated_at ? Date.parse(stack.preview_updated_at) : NaN;
  const watchLine = inviteOff
    ? turnedOffLine
    : phoneGuest
      ? guestWatchLine(stack?.accepted_count ?? 0, Number.isFinite(stamp) ? (watchNow - stamp) / 1000 : null)
      : null;
  const emptyAction = inviteOff || closed || (phoneGuest && !meChecked) ? null : !signedIn ? { label: "Sign in to join", onPress: signIn, testID: "stage-signin" }
    : !isMember ? { label: membershipBusy ? "Joining…" : "Join the party", onPress: handleJoin, testID: "stage-join" }
    : phoneGuest ? null
    : { label: COLLECT_IMAGES_LABEL, onPress: openWizard, testID: "open-wizard" };

  const meta = (
    reconnecting ? (
      <View style={styles.metaRow} testID="party-reconnecting" accessibilityRole="alert" accessibilityLabel={RECONNECTING_TEXT}>
        <Icon name="retry" size={11} color={colors.warn} />
        <Text style={[styles.metaText, { color: colors.warn }]} numberOfLines={1}>{RECONNECTING_SHORT}</Text>
      </View>
    ) : error ? (
      <View style={styles.metaRow}><Text style={[styles.metaText, { color: colors.err }]} numberOfLines={1} testID="party-error">{error}</Text></View>
    ) : (
      <View style={styles.metaRow}>
        {showLivePill(party) ? <LiveBadge /> : <Text style={[styles.metaText, { color: colors.ink3 }]} testID="party-phase">{phase === "voting" ? "VOTING" : "Closed"}</Text>}
        <Text style={styles.metaText} numberOfLines={1} testID="live-counts">{liveMetaParts({ accepted: stack?.accepted_count ?? 0, totalExposureSec: stack?.total_exposure ?? 0 }).join("  ·  ")}</Text>
        {stack?.frame_notices?.length ? <Text style={[styles.metaText, { color: colors.err }]} numberOfLines={2} testID="frame-notices">{stack.frame_notices[0].reason}{stack.frame_notices.length > 1 ? ` (+${stack.frame_notices.length - 1})` : ""}</Text> : null}
      </View>
    )
  );

  const showMoreInBar = !layout.isLandscape || chatCollapsed;
  const topBar = (
    <Animated.View
      pointerEvents={chromeHidden ? "none" : "box-none"}
      style={[styles.topBar, { top: ins.top, left: 0, width: layout.isLandscape ? layout.imageWidth : frame.width, paddingLeft: layout.hudPadL, paddingRight: 12 }, barStyle]}
      testID="live-top-bar"
    >
      <BackButton fallback="/party" variant="pill" />
      <Pressable style={styles.titlePill} onPress={openTools} accessibilityRole="button" accessibilityLabel={`${shortName}. Party tools`} testID="party-title-pill">
        <Text style={styles.title} numberOfLines={1} testID="party-name">{shortName}</Text>
        {meta}
      </Pressable>
      <AppearanceToggle compact />
      <CanvasTintToggle />
      {showMoreInBar ? (
        <Pressable style={styles.moreBtn} onPress={openTools} accessibilityRole="button" accessibilityLabel="Party tools and details" testID="party-tools-btn" hitSlop={4}>
          <Icon name="more" size={19} color={colors.ink} />
        </Pressable>
      ) : null}
    </Animated.View>
  );

  const stage = (
    <Animated.View style={[{ width: layout.imageWidth, overflow: "hidden" }, layout.isLandscape ? { height: win.height } : stageStyle]}>
      <ZoomableLiveImage
        stack={stack}
        server={server}
        partyId={String(id)}
        width={layout.imageWidth}
        height={layout.imageHeight}
        title={shortName}
        scale={zoomScale}
        hudPadL={layout.hudPadL}
        hudBottom={layout.isLandscape ? Math.max(12, ins.bottom) : 12}
        isLandscape={layout.isLandscape}
        chatCollapsed={chatCollapsed}
        onToggleChat={() => setChatCollapsed((c) => !c)}
        onToggleChrome={() => setChromeHidden((h) => !h)}
        onZoomedChange={onZoomedChange}
        emptyAction={emptyAction}
        statusLine={watchLine}
        hideVersion={phoneGuest}
        fit={true}
        topInset={topInset}
        onFrameAspect={setFrameAspect}
        pinsEnabled={isMember}
        pinRole={party.my_role || (party.is_host ? "host" : "contributor")}
        pinsClosed={closed}
        canModeratePins={!!party.is_host || party.my_role === "co-host"}
      />
      <LiveCompareLayer stack={stack} server={server} width={layout.imageWidth} height={layout.imageHeight} dockBottom={layout.isLandscape ? 48 : 48} dockLeft={layout.hudPadL} />
      {calDone && stack?.before_url ? (
        <>
          {compareOn ? (
            <View style={StyleSheet.absoluteFill} testID="live-compare">
              <CompareSlider left={server + stack.before_url} right={stack.preview_url ? server + stack.preview_url : null} width={layout.imageWidth} height={layout.imageHeight}
                leftLabel={`Before · v${stack.before_version ?? "?"}`} rightLabel={<Text style={{ color: colors.acc }}>After · v{stack.stack_version ?? "?"}</Text>} labelsTop={false} start={0.5} />
            </View>
          ) : null}
          <View style={[styles.calChips, { left: layout.hudPadL }]} pointerEvents="box-none">
            <View style={styles.calChip} testID="live-calibrated-chip">
              <Icon name="check" size={12} color={colors.acc} />
              <Text style={[styles.calChipText, { color: colors.acc }]}>Calibrated: {(stack.before_kinds ?? []).map((k: string) => KIND_PLURAL[k as CalKind] ?? k).join(" · ") || "yes"}</Text>
            </View>
            <Pressable style={[styles.calChip, compareOn && { borderColor: colors.acc }]} onPress={() => setCompareOn((c) => !c)} testID="live-compare-toggle" accessibilityRole="switch" accessibilityState={{ checked: compareOn }}>
              <Icon name="tabs" size={12} color={compareOn ? colors.acc : colors.ink} />
              <Text style={[styles.calChipText, compareOn && { color: colors.acc }]}>{compareOn ? "Compare on" : "Compare"}</Text>
            </Pressable>
          </View>
        </>
      ) : null}
    </Animated.View>
  );

  const chatFor = (topSlot: ReactNode) => (
    <KeyboardAvoidingView
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      style={liveTab !== "frames"
        ? { flex: 1, minHeight: 0, width: "100%", display: "flex", borderTopWidth: 0 }
        : layout.isLandscape
        ? { width: layout.chatWidth, borderLeftWidth: layout.chatWidth ? 1 : 0, borderLeftColor: colors.line2, display: layout.chatWidth ? "flex" : "none" }
        : { flex: 1, borderTopWidth: 1, borderTopColor: colors.line }}
      testID="live-chat-pane"
    >
      <PartyChat
        partyId={String(id)}
        isHost={!!party.is_host}
        isMember={isMember}
        signedIn={signedIn}
        onSignIn={signIn}
        variant="stream"
        myUserId={data.viewer_id ?? null}
        hostUserId={party.host?.id ?? null}
        memberCount={memberCount}
        isLandscape={layout.isLandscape}
        padLeft={layout.isLandscape ? 14 : 16}
        padRight={layout.isLandscape ? layout.chatPadR : 16}
        bottomPad={keyboardOpen || liveTab !== "frames" ? 0 : layout.bottomPad}
        compact={liveTab !== "frames"}
        placeholder={liveTab !== "frames" ? "Type a message..." : "Message the party…"}
        onMore={openTools}
        onComposerFocus={setComposerFocused}
        topSlot={topSlot === undefined ? (
          <View>
            {calRun && !calDone ? (
              <CalibrationProgress kind={calRun.kind} uploaded={calUploaded} total={calRun.frames} applyTo={calRun.applyTo}
                events={calEvents} version={calRun.version} filter={rigFilter} count={calRun.matches} onCancel={() => { setCalRun(null); asiair.cancelJob?.(); }} />
            ) : (
              <>
                {phoneGuest ? null : <UploadStrip partyId={String(id)} padLeft={14} padRight={layout.isLandscape ? layout.chatPadR : 12} onChevron={openTools} />}
                {Array.isArray(stack?.frame_warnings) && stack.frame_warnings.some((item: { code?: string }) => item.code === "coordinates_missing") ? (
                  <Text testID="coordinates-missing-warning" style={styles.calBarSub}>No coordinates - not checked against the target</Text>
                ) : null}
                {!phoneGuest && isMember && party.status === "live" && engineId ? (
                  <View style={styles.calBar} testID="live-cal-bar">
                    <View style={styles.calBarDot} />
                    <View style={{ flex: 1, minWidth: 0 }}>
                      <Text style={styles.calBarText} numberOfLines={1} testID="live-cal-t1">{calBarT1}</Text>
                      {showsUncalibratedBadge(myBadges.map((b) => b.label)) ? (
                        <UncalibratedBadge onPress={() => setUncalOpen(true)} />
                      ) : (
                        <Text style={styles.calBarSub} numberOfLines={1} testID="live-cal-t2">{calBarT2}</Text>
                      )}
                    </View>
                    <Pressable style={styles.calBtn} onPress={() => setCalOpen(true)} testID="live-cal-btn" accessibilityRole="button" accessibilityLabel="Add calibration frames">
                      <Icon name="plus" size={13} color={colors.acc} /><Text style={styles.calBtnText}>Calibration</Text>
                    </Pressable>
                  </View>
                ) : null}
              </>
            )}
          </View>
        ) : topSlot}
        hideSignIn={inviteOff}
        onJoin={handleJoin}
        onRead={() => setRoom((r) => (r.data && r.data.chat_unread ? { ...r, data: { ...r.data, chat_unread: 0 } } : r))}
      />
    </KeyboardAvoidingView>
  );
  const chat = chatFor(undefined);

  const sheetMaxH = win.height - ins.top - 12;
  const dash = liveTab !== "frames";
  const dashRole = party.is_host || party.is_acting_host ? "host" as const : "joiner" as const;
  const dashView = dashboardState(telemetry, dashRole, new Date(), { members });
  const hostBanner = failoverBanner(party);
  async function setMemberRole(memberId: number | string, role: "co-host" | "contributor") {
    try {
      await api(`/api/parties/${encodeURIComponent(String(id))}/members/${encodeURIComponent(String(memberId))}/role`, {
        method: "POST",
        body: JSON.stringify(role === "co-host" ? promoteBody() : demoteBody()),
      });
      await load();
    } catch { /* the room stays as it was */ }
  }
  const liveClock = liveTimeLabel(party.created_at || party.session_starts_at, new Date(), showLivePill(party));
  const integrationLine = dashView.empty ? "—" : formatExposureHours(dashView.integrationHours, plain.enabled);
  return (
    <View style={[styles.screen, { flexDirection: dash ? "row" : layout.direction, height: "100%", minHeight: 0 }]} testID={dash ? "live-dashboard" : (liveTab === "frames" && desktopShell ? FRAMES_FILL_LAYOUT : (layout.isLandscape ? "live-layout-landscape" : "live-layout-portrait"))}>
      <StatusBar hidden style={statusBarStyle(resolved, !dash)} />
      {dash ? (
        <View style={{ flex: 1, minHeight: 0, backgroundColor: colors.bg }} testID="live-hud">
          <View style={{ height: 38, flexDirection: "row", alignItems: "center", paddingLeft: phoneHudPad(ins.left), paddingRight: phoneHudPad(ins.right), gap: 8, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.line, backgroundColor: colors.bg }} testID="live-hud-top">
            <Pressable onPress={() => router.push("/party")} accessibilityRole="button" accessibilityLabel="Back to Parties" testID="live-hud-back">
              <Text style={{ color: colors.ink, fontFamily: font.b, fontSize: 12 }}>☰ Parties</Text>
            </Pressable>
            <Text style={{ color: colors.ink, fontFamily: font.b, fontSize: 12 }} numberOfLines={1}>Star Party</Text>
            {showLivePill(party) ? <Text style={{ color: "#FF453A", fontFamily: font.b, fontSize: 11 }}>● LIVE</Text> : null}
            <Text style={{ color: colors.ink, fontFamily: font.sb, fontSize: 12, flexShrink: 1 }} numberOfLines={1}>{party.target?.name || shortName}</Text>
            <Text style={{ color: colors.ink, fontFamily: font.m, fontSize: 11, fontVariant: ["tabular-nums"] }} numberOfLines={1}>{stack?.accepted_count ?? 0} subs</Text>
            <Text style={{ color: colors.ink, fontFamily: font.m, fontSize: 11, fontVariant: ["tabular-nums"] }} numberOfLines={1}>{integrationLine}</Text>
            <Text style={{ color: colors.muted, fontFamily: font.m, fontSize: 11, fontVariant: ["tabular-nums"] }} numberOfLines={1}>Bortle {liveBortle !== "—" ? liveBortle : (party.viewer_location?.bortle ?? party.bortle ?? "—")}</Text>
            <View style={{ flex: 1 }} />
            <AppearanceToggle compact />
            <Pressable onPress={() => router.push("/settings")} accessibilityRole="button" accessibilityLabel="Settings" style={{ width: 28, height: 28, alignItems: "center", justifyContent: "center" }}>
              <Icon name="more" size={16} color={colors.ink} />
            </Pressable>
            <Pressable onPress={() => setLiveTab("frames")} accessibilityRole="button" accessibilityLabel="Fullscreen" testID="live-hud-fullscreen" style={{ paddingHorizontal: 6, height: 28, justifyContent: "center" }}>
              <Text style={{ color: colors.acc, fontFamily: font.b, fontSize: 11 }}>Full</Text>
            </Pressable>
            <Pressable onPress={openTools} accessibilityRole="button" accessibilityLabel="Party tools and details" testID="party-tools-btn" style={{ width: 28, height: 28, alignItems: "center", justifyContent: "center" }}>
              <Icon name="more" size={16} color={colors.ink} />
            </Pressable>
          </View>
          <View style={{ flex: 1, minHeight: 0, flexDirection: "row" }}>
            <View style={{ flex: 0.74, minWidth: 0, backgroundColor: LIVE_CANVAS }} testID="live-dashboard-canvas">
              {stack?.preview_url ? (
                <Image source={{ uri: server + stack.preview_url }} style={{ width: "100%", height: "100%" }} resizeMode={lookFit === "1:1" ? "cover" : "contain"} testID="phone-live-image" />
              ) : (
                <View style={{ flex: 1, alignItems: "center", justifyContent: "center" }}>
                  <Text style={{ color: "#F5F5F7", fontFamily: font.r, fontSize: 14 }}>Waiting for the first preview.</Text>
                </View>
              )}
              <View style={{ position: "absolute", left: phoneHudPad(ins.left), right: phoneHudPad(ins.right), bottom: 8, minHeight: 36, borderRadius: 18, paddingHorizontal: 10, flexDirection: "row", alignItems: "center", gap: 8, backgroundColor: resolved === "light" ? "rgba(255,255,255,.92)" : "rgba(14,21,32,.82)" }} testID="live-look-bar">
                {([["Stretch", lookStretch, setLookStretch, 0, 2], ["Black Point", lookBlack, setLookBlack, 0, 0.2], ["Saturation", lookSat, setLookSat, 0, 2]] as const).map(([label, value, setValue, min, max]) => (
                  <View key={label} style={{ flex: 1, minWidth: 0 }}>
                    <Text style={{ color: colors.ink, fontFamily: font.m, fontSize: 9 }} numberOfLines={1}>{label}</Text>
                    <Pressable
                      onPress={() => setValue(Math.min(max, Math.max(min, Number((value + (max - min) * 0.1).toFixed(2)))))}
                      style={{ height: 6, borderRadius: 3, backgroundColor: colors.track, overflow: "hidden" }}
                      accessibilityRole="adjustable"
                      accessibilityLabel={label}
                    >
                      <View style={{ width: `${Math.round(((value - min) / (max - min)) * 100)}%`, height: 6, backgroundColor: colors.acc }} />
                    </Pressable>
                  </View>
                ))}
                <Pressable onPress={() => setLookAuto((on) => !on)} style={{ height: 24, paddingHorizontal: 8, borderRadius: 12, backgroundColor: lookAuto ? colors.acc : colors.surf3, justifyContent: "center" }}>
                  <Text style={{ color: lookAuto ? "#FFFFFF" : colors.ink, fontFamily: font.b, fontSize: 11 }}>Auto</Text>
                </Pressable>
                <Pressable onPress={() => setLookFit("1:1")} style={{ height: 24, paddingHorizontal: 8, borderRadius: 12, backgroundColor: lookFit === "1:1" ? colors.acc : colors.hudPill, borderWidth: lookFit === "1:1" ? 0 : 1, borderColor: colors.hudPillLine, justifyContent: "center" }}>
                  <Text style={{ color: lookFit === "1:1" ? "#FFFFFF" : colors.ink, fontFamily: font.b, fontSize: 11 }}>1:1</Text>
                </Pressable>
                <Pressable onPress={() => setLookFit("fit")} style={{ height: 24, paddingHorizontal: 8, borderRadius: 12, backgroundColor: lookFit === "fit" ? colors.acc : colors.hudPill, borderWidth: lookFit === "fit" ? 0 : 1, borderColor: colors.hudPillLine, justifyContent: "center" }}>
                  <Text style={{ color: lookFit === "fit" ? "#FFFFFF" : colors.ink, fontFamily: font.b, fontSize: 11 }}>Fit</Text>
                </Pressable>
              </View>
            </View>
            <View style={{ flex: 0.26, minWidth: 196, minHeight: 0, backgroundColor: colors.bg, borderLeftWidth: StyleSheet.hairlineWidth, borderLeftColor: colors.line, paddingRight: Math.max(10, ins.right) }} testID="live-inspector">
              <View style={{ flexDirection: "row", height: 28, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.line }}>
                {(["rigs", "calibration", "chat"] as const).map((tab) => (
                  <Pressable key={tab} onPress={() => setInspectTab(tab)} style={{ flex: 1, alignItems: "center", justifyContent: "center", borderBottomWidth: inspectTab === tab ? 2 : 0, borderBottomColor: colors.acc }} testID={`inspect-${tab}`}>
                    <Text style={{ color: inspectTab === tab ? colors.acc : colors.ink, fontFamily: inspectTab === tab ? font.b : font.m, fontSize: 12 }}>{tab === "rigs" ? "Rigs" : tab === "calibration" ? "Calibration" : "Chat"}</Text>
                  </Pressable>
                ))}
              </View>
              {inspectTab === "chat" ? (
                <View style={{ flex: 1, minHeight: 0 }} testID="dashboard-chat">{chatFor(null)}</View>
              ) : (
                <>
                <ScrollView style={{ flex: 1, minHeight: 0 }} contentContainerStyle={{ paddingHorizontal: 8, paddingVertical: 6, gap: 4 }}>
                  {inspectTab === "rigs" ? (
                    <>
                      <Text style={{ color: colors.ink, fontFamily: font.b, fontSize: 13 }} numberOfLines={1}>{party.name || shortName}</Text>
                      <Text style={{ color: colors.muted, fontFamily: font.r, fontSize: 11 }} numberOfLines={1}>{party.target?.name || shortName}</Text>
                      <Text style={{ color: colors.acc, fontFamily: font.m, fontSize: 11 }} numberOfLines={1}>Calibration Master · {party.party_calibration?.insufficient ? "Missing" : "Active"}</Text>
                      <Text style={{ color: colors.ink, fontFamily: font.m, fontSize: 11 }} numberOfLines={1}>Stacking · {stack?.status || "waiting"}</Text>
                      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 4 }}>
                        {[
                          ["Rigs Online", String(dashView.activeCount)],
                          ["Subs", String(stack?.accepted_count ?? 0)],
                          ["Integration", integrationLine],
                          ["Data", dashView.storage?.usedGb != null ? `${dashView.storage.usedGb} GB` : "—"],
                        ].map(([label, value]) => (
                          <View key={label} style={{ width: "47%", backgroundColor: colors.surf, borderRadius: 8, paddingVertical: 4, paddingHorizontal: 6 }}>
                            <Text style={{ color: colors.ink, fontFamily: font.b, fontSize: 13, fontVariant: ["tabular-nums"] }} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.75}>{value}</Text>
                            <Text style={{ color: colors.muted, fontFamily: font.m, fontSize: 10 }} numberOfLines={1}>{label}</Text>
                          </View>
                        ))}
                      </View>
                      <Text style={{ color: colors.ink, fontFamily: font.b, fontSize: 12 }}>Active Rigs</Text>
                      {dashView.rigs.map((rig) => (
                        <View key={rig.id} style={{ flexDirection: "row", alignItems: "center", gap: 6, minHeight: 20 }}>
                          <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: rig.status === "offline" ? colors.ink3 : "#22C55E" }} />
                          <Text style={{ color: colors.ink, fontFamily: font.m, fontSize: 12, flex: 1 }} numberOfLines={1}>{rig.name}</Text>
                          <Text style={{ color: colors.muted, fontFamily: font.m, fontSize: 11, fontVariant: ["tabular-nums"] }} numberOfLines={1}>{String(rig.accepted ?? 0)}</Text>
                        </View>
                      ))}
                    </>
                  ) : (
                    <>
                      {([
                        { kind: "dark" as const, title: "Master Dark" },
                        { kind: "flat" as const, title: "Master Flat" },
                        { kind: "bias" as const, title: "Master Bias" },
                        { kind: "darkflat" as const, title: "Dark Flats" },
                      ]).map((item) => {
                        const cam = party.party_calibration?.cameras?.[0];
                        const row = cam?.kinds?.find((entry: { kind?: string }) => entry.kind === item.kind);
                        const ready = row?.mark === "check" || savedKinds.includes(item.kind);
                        return (
                          <View key={item.kind} style={{ flexDirection: "row", justifyContent: "space-between", minHeight: 28, alignItems: "center", gap: 6 }} testID={`live-cal-row-${item.kind}`}>
                            <Text style={{ color: colors.ink, fontFamily: font.m, fontSize: 12, flex: 1 }} numberOfLines={1}>{item.title}</Text>
                            <Text style={{ color: ready ? "#16A34A" : colors.err, fontFamily: font.b, fontSize: 11 }} testID={`live-cal-status-${item.kind}`}>{ready ? "Ready" : "Missing"}</Text>
                            <Pressable
                              onPress={() => setCalPickKind(item.kind)}
                              style={{ height: 22, paddingHorizontal: 8, borderRadius: 11, backgroundColor: colors.hudPill, borderWidth: 1, borderColor: colors.hudPillLine, justifyContent: "center" }}
                              accessibilityRole="button"
                              accessibilityLabel={`Select ${item.title}`}
                              testID={`live-cal-select-${item.kind}`}
                            >
                              <Text style={{ color: colors.ink, fontFamily: font.b, fontSize: 11 }}>Select</Text>
                            </Pressable>
                          </View>
                        );
                      })}
                      <PartyCalibrationCard calibration={party.party_calibration} />
                    </>
                  )}
                  <SubArrivalMuteToggle inline muted={arrival.muted} onMuted={arrival.setMuted} />
                </ScrollView>
                <View style={{ flexDirection: "row", alignItems: "center", gap: 6, paddingHorizontal: 8, paddingVertical: 6, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.line }} testID="live-quick-chat">
                  <Pressable onPress={() => setInspectTab("chat")} style={{ flex: 1, height: 32, borderRadius: 16, borderWidth: 1, borderColor: colors.line, justifyContent: "center", paddingHorizontal: 10 }}>
                    <Text style={{ color: colors.muted, fontFamily: font.r, fontSize: 12 }} numberOfLines={1}>Type a message...</Text>
                  </Pressable>
                  <Pressable onPress={() => setInspectTab("chat")} style={{ width: 32, height: 32, borderRadius: 16, backgroundColor: colors.pri, alignItems: "center", justifyContent: "center" }} accessibilityRole="button" accessibilityLabel="Send">
                    <Icon name="up" size={14} color={colors.priInk} />
                  </Pressable>
                </View>
                </>
              )}
            </View>
          </View>
          <View style={{ height: 38, flexDirection: "row", alignItems: "center", paddingLeft: phoneHudPad(ins.left), paddingRight: phoneHudPad(ins.right), gap: 6, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.line, backgroundColor: colors.bg }} testID="live-hud-bottom">
            <Pressable onPress={() => setLiveTab("dashboard")} style={{ height: 28, paddingHorizontal: 10, borderRadius: 14, backgroundColor: liveTab === "dashboard" ? colors.accBg : colors.hudPill, borderWidth: 1, borderColor: liveTab === "dashboard" ? colors.acc : colors.hudPillLine, justifyContent: "center" }}><Text style={{ color: colors.ink, fontFamily: font.sb, fontSize: 12 }}>Live Stack</Text></Pressable>
            <Pressable onPress={() => setLiveTab("timeline")} style={{ height: 28, paddingHorizontal: 10, borderRadius: 14, backgroundColor: liveTab === "timeline" ? colors.accBg : colors.hudPill, borderWidth: 1, borderColor: liveTab === "timeline" ? colors.acc : colors.hudPillLine, justifyContent: "center" }}><Text style={{ color: colors.ink, fontFamily: font.sb, fontSize: 12 }}>Timeline</Text></Pressable>
            <Pressable onPress={() => router.push({ pathname: "/party/vote", params: { id: String(id) } })} style={{ height: 28, paddingHorizontal: 10, borderRadius: 14, backgroundColor: colors.hudPill, borderWidth: 1, borderColor: colors.hudPillLine, justifyContent: "center" }}><Text style={{ color: colors.ink, fontFamily: font.sb, fontSize: 12 }}>Target Vote</Text></Pressable>
            <View style={{ flex: 1 }} />
            <Pressable onPress={openWizard} style={{ height: 30, paddingHorizontal: 12, borderRadius: 15, backgroundColor: colors.pri, justifyContent: "center", marginRight: 4 }} testID="collect-images">
              <Text style={{ color: colors.priInk, fontFamily: font.b, fontSize: 12 }}>Start Imaging</Text>
            </Pressable>
          </View>
          {liveTab === "timeline" ? (
            <View style={{ position: "absolute", left: 8, right: "28%", top: 46, bottom: 46, backgroundColor: colors.bg, padding: 8 }} testID="live-timeline">
              <PhoneTimeline data={timeline} loading={timelineLoading} />
            </View>
          ) : null}
        </View>
      ) : desktopShell || layout.isLandscape ? (
        <>
          {stage}
          {chat}
          {topBar}
          <View style={{ position: "absolute", top: ins.top + 48, left: 12, right: 12, zIndex: 12 }}><LiveTabs tab={liveTab} onChange={setLiveTab} /></View>
          {warning.show ? (
            <View style={{ position: "absolute", top: ins.top + 96, left: 12, right: 12, zIndex: 12 }} pointerEvents="box-none">
              <ContributeBanner warning={warning} onCollect={openWizard} showCollect={false} />
            </View>
          ) : null}
        </>
      ) : (
        <PhoneImmersive
          imageUrl={stack?.preview_url ? server + stack.preview_url : null}
          target={party.target?.name || shortName}
          liveTime={liveClock}
          integration={integrationLine}
          expanded={!chatCollapsed}
          onExpandedChange={(open) => setChatCollapsed(!open)}
          tab="frames"
          onTabChange={setLiveTab}
          chat={chat}
          rejected={stack?.frame_notices || telemetry?.rejections || []}
          members={members}
          subCount={stack?.accepted_count}
          onOpenTools={openTools}
          onOpenCalibration={() => setCalOpen(true)}
          calibrationLine={calBarT1}
          onShare={() => { void Share.share({ message: inviteText(party, server) }).catch(() => {}); }}
        />
      )}
      <UncalibratedHelp visible={uncalOpen} onClose={() => setUncalOpen(false)} onAdd={() => { setUncalOpen(false); setCalOpen(true); }} />
      <CalibrationSheet visible={calOpen} onClose={() => setCalOpen(false)} stackId={engineId} found={foundCal} onStart={startCalibration}
        rig={myRig ? { name: myRig.name ?? "My rig", line: [myRig.camera, myRig.telescope].filter(Boolean).join(" · "), photo: myRig.photo } : null} />
      <LiveCalibrationPicker
        visible={!!calPickKind}
        kind={calPickKind}
        rigId={activeRig}
        onClose={() => setCalPickKind(null)}
        onChange={() => {
          if (!activeRig) return;
          api(calibrationEndpoint(activeRig)).then((body) => {
            const kinds = [...new Set((body?.selections ?? []).map((row: { kind?: string }) => row.kind).filter((kind: string | undefined): kind is string => !!kind))] as string[];
            setSavedKinds(kinds);
          }).catch(() => {});
        }}
      />

      <Modal visible={toolsOpen} animationType="slide" transparent onRequestClose={() => setToolsOpen(false)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <View style={styles.sheetBackdrop}>
          <Pressable style={StyleSheet.absoluteFill} onPress={() => setToolsOpen(false)} testID="party-tools-scrim" />
          <View style={[styles.sheet, { maxHeight: sheetMaxH }, layout.isLandscape && { maxWidth: 520, alignSelf: "center", width: "100%" }]} testID="party-tools-sheet">
            <View style={styles.grabber} />
            <ScrollView contentContainerStyle={{ gap: 12, paddingBottom: bpad }} keyboardShouldPersistTaps="handled">
              <AppearanceToggle />
              <SubArrivalMuteToggle inline muted={arrival.muted} onMuted={arrival.setMuted} />
              <CanvasTintToggle />
              <View style={styles.sheetHeader}>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={styles.sheetTitle} numberOfLines={1}>{party.name || shortName}</Text>
                  <View style={[styles.metaRow, { marginTop: 4 }]}>
                    {showLivePill(party) ? <LiveBadge /> : null}
                    <Text style={styles.sheetMeta} numberOfLines={1}>
                      {shortNightLabel(party.night_label)}{party.host?.display_name ? ` · Host ${party.host.display_name}` : ""} · {membersLabel(memberCount)}
                    </Text>
                  </View>
                </View>
                <Pressable onPress={() => setToolsOpen(false)} hitSlop={10} testID="party-tools-close" accessibilityRole="button" style={{ minHeight: 44, minWidth: 44, justifyContent: "center" }}>
                  <Text style={styles.done}>Done</Text>
                </Pressable>
              </View>

              {panel === "rename" ? (
                <View testID="rename-panel" style={{ gap: 10 }}>
                  <Text style={styles.label}>RENAME PARTY</Text>
                  <TextInput style={styles.field} value={renaming} onChangeText={setRenaming} maxLength={NAME_MAX} autoFocus testID="rename-input"
                    placeholder="Give your party a name" placeholderTextColor={colors.ink3} accessibilityLabel="Party name" />
                  {nameError(renaming) ? <Text style={styles.err}>{nameError(renaming)}</Text> : null}
                  <PrimaryButton title="Save name" height={50} onPress={saveName} disabled={!!nameError(renaming)} busy={changeBusy} testID="rename-save" />
                  <Pressable onPress={() => setPanel(null)} style={styles.textBtn}><Text style={styles.link}>Cancel</Text></Pressable>
                </View>
              ) : panel === "histogram" ? (
                <View testID="histogram-panel" style={{ gap: 10 }}>
                  <Text style={styles.label}>HISTOGRAM</Text>
                  <Text style={styles.sub}>The stretch histogram of the live stack. It sits in this menu so Dashboard can be the first Live View tab.</Text>
                  <View style={{ flexDirection: "row", alignItems: "flex-end", gap: 4, height: 72 }}>
                    {[18, 28, 46, 70, 92, 64, 40, 22].map((h, i) => <View key={i} style={{ flex: 1, height: h, borderRadius: 3, backgroundColor: colors.pri }} />)}
                  </View>
                  <Pressable onPress={() => setPanel(null)} style={styles.textBtn}><Text style={styles.link}>Back</Text></Pressable>
                </View>
              ) : panel === "target" ? (
                <View testID="change-target-panel" style={{ gap: 10 }}>
                  <Text style={styles.label}>CHANGE TARGET</Text>
                  <Text style={styles.sub}>Pick the new target. Subs already stacked stay in their own stack; new subs start a fresh stack.</Text>
                  <TargetSearch busy={changeBusy} cta="Change target" onPick={(t) => changeTarget(t)} />
                  <Pressable onPress={() => setPanel(null)} style={styles.textBtn}><Text style={styles.link}>Cancel</Text></Pressable>
                </View>
              ) : (
                <>
                  {job && progress ? (
                    <View style={[glassCard, styles.card]} testID="sheet-upload-card">
                      <View style={styles.cardRow}>
                        <Icon name="upload" size={17} color={colors.pri} />
                        <Text style={styles.cardTitle}>{progress.done ? "Upload finished" : job.phase === "paused" ? "Upload paused" : "Uploading to the party"}</Text>
                        <Text style={[styles.cardTitle, { color: colors.pri, flex: 0 }]}>{progress.percent}%</Text>
                      </View>
                      <Text style={styles.sub} numberOfLines={2}>{progress.uploaded} of {progress.total}{progress.calibration ? ` · ${progress.calibration}` : ` · ${progress.label}`}</Text>
                      <View style={styles.bar}><View style={[styles.barFill, { width: `${progress.percent}%` }]} /></View>
                      <View style={styles.cardRow}>
                        <Pressable style={{ flex: 1 }} onPress={() => { setToolsOpen(false); router.push("/asiair/transfer"); }}><Text style={styles.foot}>Tap for the upload queue</Text></Pressable>
                        {progress.failed || job.phase === "paused" ? (
                          <Pressable style={[styles.smallPill, { borderColor: colors.warn }]} onPress={() => asiair.retryJob()}><Text style={[styles.smallPillText, { color: colors.warn }]}>Retry</Text></Pressable>
                        ) : !progress.done ? (
                          <Pressable style={styles.smallPill} onPress={() => asiair.cancelJob()} testID="cancel-upload"><Text style={styles.smallPillText}>Cancel</Text></Pressable>
                        ) : null}
                      </View>
                    </View>
                  ) : null}

                  {stack?.frame_notices?.length ? <View testID="frame-notice-list" style={{ gap: 8 }}>
                    <Text style={styles.label}>FRAMES NOT STACKED</Text>
                    {stack.frame_notices.map((notice: { member?: string; file?: string; reason: string }, index: number) => (
                      <Text key={`${notice.file ?? ""}-${index}`} style={[styles.sub, { color: colors.err }]}>{notice.member ? `${notice.member}: ` : ""}{notice.reason}</Text>
                    ))}
                  </View> : null}

                  <WatchCard partyId={String(id)} />

                  {inviteOff || !meChecked ? null : !signedIn ? (
                    <PrimaryButton title="Sign in to join" height={50} onPress={() => { setToolsOpen(false); signIn(); }} testID="sheet-signin" />
                  ) : !isMember && !closed ? (
                    <PrimaryButton title={membershipBusy ? "Joining…" : "Join the party"} height={50} onPress={handleJoin} busy={membershipBusy} testID="sheet-join" />
                  ) : null}

                  {isMember && party.status === "live" ? (
                    <View>
                      <Text style={styles.label}>SHOOTING WITH</Text>
                      {rigs.length ? (
                        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
                          {rigs.map((r) => {
                            const on = r.id === joinRig(rigs, rigId);
                            return (
                              <Pressable key={r.id} onPress={() => setRigId(r.id)} accessibilityRole="radio" accessibilityState={{ checked: on }} style={[styles.rigChip, on && styles.rigChipOn, { flexDirection: "row", alignItems: "center", gap: 10 }]}>
                                <RigAvatar name={r.name} photo={(r as any).photo} blurhash={(r as any).blurhash} size={36} />
                                <View>
                                  <Text style={[styles.rigName, on && { color: colors.acc }]}>{r.name}</Text>
                                  <Text style={styles.rigSub}>{r.camera?.model || "Camera"}{r.telescope?.model ? ` · ${r.telescope.model}` : ""}</Text>
                                </View>
                              </Pressable>
                            );
                          })}
                        </ScrollView>
                      ) : (
                        <Pressable onPress={() => { setToolsOpen(false); router.push("/profile/rig"); }} style={[styles.textBtn, { minHeight: 44, justifyContent: "center" }]}><Text style={[styles.link, { color: colors.acc }]}>Add your rig (camera + scope) ›</Text></Pressable>
                      )}
                    </View>
                  ) : null}

                  {warning.show ? <ContributeBanner warning={warning} /> : null}

                  {isMember && party.my_role !== "spectator" && !closed ? (
                    <View style={{ gap: 6 }}>
                      <PrimaryButton title={COLLECT_IMAGES_LABEL} height={50} onPress={openWizard} testID="sheet-upload" />
                      <CollectImagesHowto />
                    </View>
                  ) : null}

                  {isMember ? <PartyCalibrationCard calibration={party.party_calibration} /> : null}

                  {isMember && engineId ? (
                    <View testID="sheet-calibration">
                      <Text style={styles.label}>CALIBRATION · YOUR RIG</Text>
                      <Pressable style={[glassCard, styles.card, { gap: 8 }]} onPress={() => { setToolsOpen(false); setCalOpen(true); }} testID="sheet-add-calibration" accessibilityRole="button">
                        <View style={styles.cardRow}>
                          <View style={styles.calIco}><Icon name="layers" size={15} color={colors.acc} /></View>
                          <View style={{ flex: 1, minWidth: 0 }}>
                            <Text style={styles.cardTitle}>Add calibration frames</Text>
                            <View style={{ flexDirection: "row", gap: 6, marginTop: 4, flexWrap: "wrap" }}>
                              {myBadges.map((b) => b.label === "Uncalibrated" ? (
                                <UncalibratedBadge key={b.label} onPress={() => { setToolsOpen(false); setUncalOpen(true); }} />
                              ) : (
                                <Text key={b.label} style={[styles.calBadge, b.tone === "ok" ? styles.calOk : b.tone === "warn" ? styles.calWarn : styles.calMuted]}>{b.tone === "warn" ? "⚠ " : ""}{b.label}</Text>
                              ))}
                            </View>
                          </View>
                          <Icon name="chev" size={16} color={colors.ink3} />
                        </View>
                        <Text style={styles.sub}>{offer.text ?? (offer.canRecalibrate ? `Flats fix dust donuts and dark corners. Adding them now re-calibrates the ${offer.count} subs you already sent.` : "Flats fix dust donuts and dark corners. New frames apply to your next subs.")}</Text>
                        {skippedLines.map((t) => <Text key={t} style={[styles.sub, { color: colors.warn }]} testID="cal-skipped">{t}</Text>)}
                      </Pressable>
                    </View>
                  ) : null}

                  <View style={[glassCard, { borderRadius: 16, padding: 0, overflow: "hidden" }]}>
                    <ListRow icon="share" label="Invite" value={`party #${party.id}`} testID="invite" onPress={() => Share.share({ message: inviteText(party, server) }).catch(() => {})} />
                    {party.is_host ? (
                      <>
                        <ListRow icon="share" label={WALKUP_QR_LABEL} testID="walkup-qr-open" onPress={() => { void openWalkupQr(); }} />
                        <ListRow icon="share" label={SPECTATOR_SHARE} testID="spectator-share" onPress={() => { void shareSpectatorLink(); }} />
                        {spectatorOn ? <ListRow icon="share" label={SPECTATOR_REVOKE} testID="spectator-revoke" onPress={() => { void revokeSpectatorLink(); }} /> : null}
                      </>
                    ) : null}
                    {(desktopShell || mobileHostSession) && party.is_host ? (
                      <>
                        <ListRow icon="pencil" label="Rename party" testID="rename-party" onPress={() => { setRenaming(shortName); setPanel("rename"); }} />
                        {!closed ? <ListRow icon="target" label="Change target" value={party.target?.name ?? ""} testID="change-target" onPress={() => { setNotice(""); setPanel("target"); }} /> : null}
                      </>
                    ) : (
                      <View style={styles.locked} testID="host-only-notice">
                        <Icon name="target" size={16} color={colors.ink3} />
                        <Text style={styles.lockedText}>{desktopShell || mobileHostSession
                          ? `Only the host can rename the party or change the target${party.target?.name ? ` (${party.target.name})` : ""}.`
                          : "This phone joins a party. Rename and target changes stay with the host."}</Text>
                      </View>
                    )}
                    <ListRow icon="layers" label="Histogram" testID="open-histogram" onPress={() => setPanel("histogram")} />
                    <ListRow icon="layers" label="Masters" value="group + every rig" testID="open-masters"
                      onPress={() => { setToolsOpen(false); router.push({ pathname: "/party/masters", params: { party: String(id) } }); }} />
                    <ListRow icon="trophy" label="Leaderboard" last value={leaderboardRowText(myBoard, data.leaderboard, data.party?.stack?.accepted_count)}
                      onPress={() => { setToolsOpen(false); router.push({ pathname: "/party/leaderboard", params: { party: String(id) } }); }} testID="leaderboard" />
                    {boardOpen && data.leaderboard?.length ? (
                      <View style={{ paddingHorizontal: 14, paddingBottom: 10, gap: 4 }} testID="leaderboard-rows">
                        {data.leaderboard.map((row: any, i: number) => (
                          <Text key={row.display_name} style={styles.sub}>{i + 1}. {row.display_name} · {row.minutes} min · {row.sub_count} subs</Text>
                        ))}
                      </View>
                    ) : null}
                  </View>
                  {notice ? <Text style={styles.sub} testID="change-notice">{notice}</Text> : null}
                  {party.previous_stacks?.length ? (
                    <Text style={styles.foot}>Earlier target: {party.previous_stacks.map((p: any) => `${p.accepted} sub(s) kept in “${p.name}”`).join(", ")}</Text>
                  ) : null}

                  <View style={{ flexDirection: "row", gap: 10 }}>
                    <Pressable style={styles.tile} onPress={() => { setToolsOpen(false); router.push({ pathname: "/master", params: { party: String(id) } }); }}
                      accessibilityLabel="Open master tabs: Color, L, R, G, B, Ha, OIII, SII and Blend" testID="open-master">
                      <Icon name="tabs" size={18} color={colors.acc} />
                      <View style={{ flex: 1, minWidth: 0 }}><Text style={styles.tileTitle}>Master tabs</Text><Text style={styles.tileSub} numberOfLines={1}>Color · mono · Ha</Text></View>
                    </Pressable>
                    <Pressable style={styles.tile} onPress={() => { setToolsOpen(false); router.push({ pathname: "/sky", params: { party: String(id) } }); }}
                      accessibilityLabel="Sky view: everyone's field of view on the target" testID="open-sky">
                      <Icon name="sky" size={18} color={colors.acc} />
                      <View style={{ flex: 1, minWidth: 0 }}><Text style={styles.tileTitle}>Sky view</Text><Text style={styles.tileSub} numberOfLines={1}>Everyone's frames</Text></View>
                    </Pressable>
                  </View>

                  {members.length ? (
                    <View testID="party-members">
                      <RoomList members={members} partyId={String(id)} meId={meId} isHost={!!party.is_host} onRoleChanged={() => void load()} />
                    </View>
                  ) : null}

                  <StackLookPanel stackId={engineId} canEdit={!!party.is_host} initial={party.stack?.display_look} />
                  <PartyLifecycle party={party} onChanged={(next) => {
                    const updated = partyAfterLifecycle(roomRef.current.data?.party, next);
                    if (updated && updated !== roomRef.current.data?.party && roomRef.current.data) {
                      const tick = roomRef.current.clock + 1;
                      roomRef.current = applyPartyResponse(
                        { ...roomRef.current, clock: tick },
                        tick,
                        { ...roomRef.current.data, party: updated },
                      );
                      setRoom(roomRef.current);
                    }
                    void load();
                  }} />

                  {isMember && !party.is_host && !closed ? (
                    <Pressable style={styles.leave} onPress={handleLeave} disabled={membershipBusy} testID="leave-party" accessibilityRole="button">
                      <Text style={styles.leaveText}>{membershipBusy ? "Leaving…" : "Leave party"}</Text>
                    </Pressable>
                  ) : null}
                </>
              )}
            </ScrollView>
          </View>
        </View>
      </Modal>
      <SubArrivalHost toast={arrival.toast} muted={arrival.muted} onMuted={arrival.setMuted} showMute={!dash} />
      <WalkupQrNative
        open={qrOpen}
        url={qrUrl}
        targetName={party.target?.name || shortName}
        night={nightMode.night}
        revoked={qrRevoked}
        fullscreen={qrFull}
        onClose={() => { setQrOpen(false); setQrFull(false); }}
        onCopy={() => { void shareSpectatorLink(); }}
        onRotate={() => { void rotateSpectatorLink(); }}
        onToggleFullscreen={() => setQrFull((value) => !value)}
      />
      {dash ? null : (
        <View pointerEvents="box-none" style={{ position: "absolute", right: 12, top: ins.top + 8, zIndex: 2 }}>
          <TheaterSession
            imageUrl={stack?.preview_url ? server + stack.preview_url : null}
            title={party.target?.name || shortName}
            live={showLivePill(party)}
            subs={stack?.accepted_count ?? 0}
            integration={integrationLine}
            compactTrigger
            showTrigger={!toolsOpen}
            stack={stack}
          />
        </View>
      )}
    </View>
  );
}

const styles = themedSheet(() => ({
  calChips: { position: "absolute", right: 12, bottom: 12, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  calChip: { flexDirection: "row", alignItems: "center", gap: 5, height: 28, borderRadius: 14, paddingHorizontal: 10, backgroundColor: colors.hud, borderWidth: 1, borderColor: colors.hair },
  calChipText: { color: colors.ink, fontFamily: font.b, fontSize: 12 },
  calBar: { flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 14, paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: colors.line, backgroundColor: colors.surf },
  calBarDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: colors.acc },
  calBarText: { color: colors.ink, fontFamily: font.sb, fontSize: 15 },
  calBarSub: { color: colors.ink2, fontFamily: font.r, fontSize: 12, marginTop: 1 },
  calBtn: { flexDirection: "row", alignItems: "center", gap: 4, minHeight: 32, minWidth: 44, borderRadius: 16, paddingHorizontal: 12, borderWidth: StyleSheet.hairlineWidth, borderColor: colors.hair, backgroundColor: colors.surf },
  calBtnText: { color: colors.acc, fontFamily: font.b, fontSize: 13 },
  calIco: { width: 30, height: 30, borderRadius: 9, backgroundColor: colors.accBg, alignItems: "center", justifyContent: "center" },
  calBadge: { fontFamily: font.b, fontSize: 12, paddingHorizontal: 7, paddingVertical: 2, borderRadius: 6, overflow: "hidden" },
  calOk: { color: colors.acc, backgroundColor: colors.accBg },
  calWarn: { color: colors.warn, backgroundColor: colors.warnBg },
  calMuted: { color: colors.ink3, backgroundColor: colors.surf2 },
  screen: { flex: 1, backgroundColor: colors.bg },
  dashKicker: { color: colors.ink2, fontFamily: font.b, fontSize: 12, letterSpacing: 1.2, textTransform: "uppercase", marginTop: 8 },
  dashTitle: { color: colors.ink, fontFamily: font.xb, fontSize: 30, lineHeight: 36, marginTop: 2 },
  loadingBar: { flexDirection: "row", alignItems: "center", gap: 10, height: 44 },
  loadingText: { color: colors.ink2, fontSize: 14, fontFamily: font.m, flex: 1 },
  topBar: { position: "absolute", height: 44, flexDirection: "row", alignItems: "center", gap: 8, zIndex: 10 },
  titlePill: { ...glassPill, borderRadius: 18, flex: 1, minWidth: 0, height: 36, paddingHorizontal: 12, justifyContent: "center" },
  title: { color: colors.ink, fontSize: 14, lineHeight: 17, fontFamily: font.b },
  metaRow: { flexDirection: "row", alignItems: "center", gap: 5, minWidth: 0 },
  metaText: { color: colors.ink2, fontSize: 12, lineHeight: 16, fontFamily: font.sb, flexShrink: 1 },
  moreBtn: { ...glassPill, width: 44, height: 44, alignItems: "center", justifyContent: "center" },
  chatToggle: { alignSelf: "flex-end", minHeight: 32, minWidth: 44, paddingHorizontal: 14, borderRadius: 16, backgroundColor: colors.surf, borderWidth: StyleSheet.hairlineWidth, borderColor: colors.hair, alignItems: "center", justifyContent: "center" },
  chatToggleText: { color: colors.ink, fontFamily: font.sb, fontSize: 13 },
  sheetBackdrop: { flex: 1, backgroundColor: colors.backdrop, justifyContent: "flex-end" },
  sheet: { backgroundColor: colors.sheet, borderTopWidth: 1, borderColor: colors.line2, borderTopLeftRadius: 22, borderTopRightRadius: 22, paddingHorizontal: 16, paddingTop: 8 },
  grabber: { alignSelf: "center", width: 36, height: 5, borderRadius: 3, backgroundColor: colors.line2, marginBottom: 10 },
  sheetHeader: { flexDirection: "row", alignItems: "flex-start", gap: 12 },
  sheetTitle: { color: colors.ink, fontSize: 17, fontFamily: font.xb },
  sheetMeta: { color: colors.ink3, fontSize: 12.5, fontFamily: font.m, flexShrink: 1 },
  done: { color: colors.acc, fontSize: 16, fontFamily: font.sb },
  label: { ...type.label, color: colors.ink3, marginBottom: 8 },
  card: { borderRadius: 16, paddingVertical: 12, paddingHorizontal: 14, gap: 8 },
  cardRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  cardTitle: { color: colors.ink, fontSize: 15, fontFamily: font.b, flex: 1 },
  sub: { color: colors.ink2, fontSize: 12.5, lineHeight: 17, fontFamily: font.r },
  foot: { color: colors.ink3, fontSize: 12, fontFamily: font.r },
  bar: { height: 4, borderRadius: 2, backgroundColor: colors.track, overflow: "hidden" },
  barFill: { height: 4, backgroundColor: colors.pri },
  smallPill: { height: 30, borderRadius: 15, borderWidth: 1, borderColor: colors.line2, paddingHorizontal: 14, alignItems: "center", justifyContent: "center" },
  smallPillText: { color: colors.ink2, fontSize: 13, fontFamily: font.sb },
  rigChip: { height: 52, borderRadius: 14, borderWidth: 1, borderColor: colors.line2, backgroundColor: colors.surf, paddingHorizontal: 12, justifyContent: "center" },
  rigChipOn: { backgroundColor: colors.accBg, borderColor: colors.acc },
  rigName: { color: colors.ink, fontSize: 14, fontFamily: font.sb },
  rigSub: { color: colors.ink3, fontSize: 12, fontFamily: font.r, marginTop: 2 },
  locked: { flexDirection: "row", gap: 10, alignItems: "center", paddingHorizontal: 14, paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: colors.line },
  lockedText: { color: colors.ink3, fontSize: 13, fontFamily: font.r, flex: 1 },
  tile: { flex: 1, height: 50, borderRadius: 14, backgroundColor: colors.surf2, borderWidth: 1, borderColor: colors.line, flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 12 },
  tileTitle: { color: colors.ink, fontSize: 14, fontFamily: font.sb },
  tileSub: { color: colors.ink2, fontSize: 12, fontFamily: font.r },
  memberChips: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  memberChip: { borderRadius: 999, borderWidth: 1, borderColor: colors.line2, paddingHorizontal: 10, paddingVertical: 5, backgroundColor: colors.surf },
  memberChipHost: { borderColor: colors.pri },
  memberChipText: { color: colors.ink, fontSize: 13, fontFamily: font.sb },
  leave: { height: 46, borderRadius: 23, borderWidth: 1, borderColor: colors.errLine, alignItems: "center", justifyContent: "center" },
  leaveText: { color: colors.err, fontSize: 15, fontFamily: font.sb },
  field: { height: 56, borderRadius: 14, backgroundColor: colors.field, borderWidth: 1, borderColor: colors.fieldLine, color: colors.ink, fontSize: 17, fontFamily: font.r, paddingHorizontal: 16 },
  err: { color: colors.err, fontSize: 14, fontFamily: font.sb },
  textBtn: { paddingVertical: 8, alignItems: "center" },
  link: { color: colors.acc, fontSize: 15, fontFamily: font.sb },
}));
