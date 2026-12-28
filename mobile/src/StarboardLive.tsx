import { Link, useRouter } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent, PointerEvent as ReactPointerEvent } from "react";
import { api, ApiError, fetchCredentials, getServer, getToken } from "./api";
import { dashboardState, goalFields, goalLabel, liveTimeLabel, type TelemetryPayload } from "./dashboardModel";
import { savedPickBadges } from "./calibrationStatus";
import { calibrationEndpoint } from "./calibrationSelection";
import { PartyCalibrationStarboard } from "./PartyCalibrationStarboard";
import { assignColors, coordinateWarningLabel, FRAMES_FILL_LAYOUT, framesFillLayout, framePixels, interpretView, keepRevision, STARBOARD_SAVED_PICKS, COORDINATES_MISSING_WARNING, telemetryStale, viewRequest, type PersonalPick, type StackView } from "./liveView";
import { formatPartyTime } from "./partyTime";
import { ingestPrompt, partyAfterLifecycle, showLivePill } from "./partyUtils";
import { demoteBody, failoverBanner, promoteBody } from "./cohost";
import { LiveDashboard } from "./starboard/LiveDashboard";
import { LiveMorePanel } from "./LiveMorePanel";
import { LiveAnnotationsOverlay, LiveAnnotationsToggle, useLiveLabels } from "./LiveAnnotationsOverlay";
import { LiveImagePinsOverlay } from "./LiveImagePinsOverlay";
import { LiveCompareLayer } from "./LiveCompareLayer";
import { chatAfterResize, chatDefaultOpen } from "./dashboardLayout";
import { darkSkyLiveUrl } from "./skyBrightness";
import { ContributorTimeline, type TimelinePayload } from "./starboard/ContributorTimeline";
import { StarboardLook } from "./StarboardLook";
import { StarboardFinalMasters } from "./StarboardFinalMasters";
import { useAsiair } from "./asiair/rn/controller";
import { COLLECT_IMAGES_HOWTO, COLLECT_IMAGES_LABEL, contributeWarning, partyHasMemberSubs, rigIsConnected } from "./partyContribute";
import { SPECTATOR_COPY, SPECTATOR_REVOKE, spectatorWatchUrl, type SpectatorLinkStatus } from "./spectatorLink";
import { WalkupQrModal } from "./WalkupQrModal";
import { WALKUP_QR_LABEL, walkupWatchUrl } from "./walkupQr";
import type { SessionScore } from "./lifetime";
import { usePlainLanguage } from "./usePlainLanguage";
import { targetBlurb } from "./targetBlurb";
import { StarboardRecap } from "./StarboardRecap";
import { NightEmergenceExport } from "./NightEmergenceExport";
import { fovFootprints, frameFootprints, frameKey, overlapIntersection, type SkyData, type SkyFrame } from "./sky";
import { scrollChatList, visibleChatBody } from "./chatDisplay";
import { lastRejectLine, rejectionLabel, rejectionsByMember, type RejectionNotice } from "./rejectReasons";
import { ADD_CALIBRATION_FRAMES, UNCALIBRATED_BADGE, UNCALIBRATED_EXPLAIN, showsUncalibratedBadge } from "./uncalibratedCopy";
import { applyNightClass, readCanvasColorPref, readNightPref, webStore, writeCanvasColorPref } from "./nightTheme";
import { useSubArrivalMoments } from "./useSubArrivalMoments";
import { SubArrivalHost } from "./SubArrivalToast";
import { CrossfadeStackPicture } from "./CrossfadeStackImage";
import { TheaterLiveView } from "./TheaterLiveView";
import { useTheaterMode } from "./useTheaterMode";

type Master = { rig: string; filter: string; channel: string; subs: number };
type Member = { id: number | string; display_name?: string; is_host?: boolean; role?: string | null; calibration?: { flat?: boolean; dark?: boolean; bias?: boolean; darkflat?: boolean; status?: string }; autocal?: { active?: boolean }; rig?: { name?: string } | null };
type ChatMessage = { id: number; body: string; display_name?: string; deleted?: boolean; created_at?: string };
type MyRig = { id: number; name?: string; camera?: { color?: string }; filter?: { model?: string } | null };

const TABS = ["dashboard", "frames", "timeline"] as const;

export function StarboardLive({ partyId }: { partyId: string }) {
  const router = useRouter();
  const stage = useRef<HTMLDivElement>(null);
  const [telemetry, setTelemetry] = useState<TelemetryPayload | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [stackId, setStackId] = useState<string | null>(null);
  const [tab, setTab] = useState<(typeof TABS)[number]>("dashboard");
  const [stackView, setStackView] = useState<StackView>("global");
  const [processed, setProcessed] = useState(false);
  const [personal, setPersonal] = useState<PersonalPick>({ rig: "", filter: "", channel: "" });
  const [masters, setMasters] = useState<Master[]>([]);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [banner, setBanner] = useState("");
  const [error, setError] = useState("");
  const [revision, setRevision] = useState<number | null>(null);
  const [zoom, setZoom] = useState({ scale: 1, x: 0, y: 0 });
  const [showFrames, setShowFrames] = useState(false);
  const [showFov, setShowFov] = useState(false);
  const [showLabels, toggleLabels] = useLiveLabels(false);
  function openOverlay(kind: "fov" | "frames") {
    setTab("frames");
    if (kind === "fov") setShowFov(true);
    else setShowFrames(true);
  }
  const [sky, setSky] = useState<SkyData | null>(null);
  const [hidden, setHidden] = useState<string[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [chat, setChat] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [chatOpen, setChatOpen] = useState(false);
  const chatOpenRef = useRef(chatOpen);
  chatOpenRef.current = chatOpen;
  const [listOpen, setListOpen] = useState(false);
  const [statusOpen, setStatusOpen] = useState(false);
  const [box, setBox] = useState({ w: 1280, h: 800 });
  const [invite, setInvite] = useState("");
  const [spectatorOn, setSpectatorOn] = useState(false);
  const [qrOpen, setQrOpen] = useState(false);
  const [qrUrl, setQrUrl] = useState("");
  const [qrRevoked, setQrRevoked] = useState(false);
  const [savedKinds, setSavedKinds] = useState<string[]>([]);
  const [uncalOpen, setUncalOpen] = useState(false);
  const [warningCodes, setWarningCodes] = useState<string[]>([]);
  const [party, setParty] = useState<any>(null);
  const [viewerId, setViewerId] = useState<number | string | null>(null);
  const arrival = useSubArrivalMoments(party?.stack ?? null, telemetry, partyId);
  const [partyBoard, setPartyBoard] = useState<{ display_name?: string; sub_count?: number }[]>([]);
  const asiairState = useAsiair();
  const partyTicket = useRef(0);
  const [lookPreview, setLookPreview] = useState<string | null>(null);
  const [lookClose, setLookClose] = useState(0);
  const [confirmClose, setConfirmClose] = useState(false);
  const [lifecycleBusy, setLifecycleBusy] = useState(false);
  const [natural, setNatural] = useState({ w: 1000, h: 1000 });
  const [nightOn, setNightOn] = useState(() => readNightPref(webStore()));
  const [inspectColor, setInspectColor] = useState(() => readCanvasColorPref(webStore()));
  const theater = useTheaterMode(true);
  useEffect(() => {
    if (typeof document === "undefined") return;
    if (document.querySelector('link[href="/static/starboard/starboard.css"], link#starparty-desktop')) return;
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = "/static/starboard/starboard.css";
    link.id = "starparty-starboard-css";
    document.head.appendChild(link);
  }, []);
  useEffect(() => {
    const root = document.documentElement;
    const sync = () => {
      setNightOn(root.classList.contains("night"));
      setInspectColor(root.classList.contains("canvas-color"));
    };
    const observer = new MutationObserver(sync);
    observer.observe(root, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, []);
  const [myRigs, setMyRigs] = useState<MyRig[]>([]);
  const [diskUsed, setDiskUsed] = useState<number | null>(null);
  const [diskFree, setDiskFree] = useState<number | null>(null);
  const [timeline, setTimeline] = useState<TimelinePayload | null>(null);
  const [timelineLoading, setTimelineLoading] = useState(false);
  const [scores, setScores] = useState<SessionScore[]>([]);
  const imageUrlRef = useRef<string | null>(null);
  const revisionRef = useRef<number | null>(null);
  const host = typeof document !== "undefined" && Boolean(document.querySelector('meta[name="starparty-local-host"]'));
  useEffect(() => {
    let lastWidth = window.innerWidth;
    let autoClosedChat = false;
    const read = () => {
      setBox({ w: window.innerWidth, h: window.innerHeight });
      if (window.innerWidth === lastWidth) return;
      const next = chatAfterResize(lastWidth, window.innerWidth, chatOpenRef.current, autoClosedChat);
      lastWidth = window.innerWidth;
      autoClosedChat = next.autoClosed;
      if (next.chatOpen !== chatOpenRef.current) setChatOpen(next.chatOpen);
    };
    read();
    if (chatDefaultOpen(window.innerWidth)) setChatOpen(true);
    window.addEventListener("resize", read);
    return () => window.removeEventListener("resize", read);
  }, []);

  const loadTelemetry = useCallback(async () => {
    try {
      const body = await api(`/api/parties/${encodeURIComponent(partyId)}/telemetry`);
      setTelemetry(body);
      setStackId(body?.party?.stack_id || null);
      setError("");
    } catch (failure) {
      setError(failure instanceof ApiError && failure.status === 403 ? "Join this party to see the live session." : "Live numbers are unavailable.");
    }
  }, [partyId]);

  useEffect(() => {
    void loadTelemetry();
    const timer = setInterval(() => void loadTelemetry(), 5000);
    return () => clearInterval(timer);
  }, [loadTelemetry]);

  const loadParty = useCallback(async () => {
    const ticket = ++partyTicket.current;
    try {
      const body = await api(`/api/parties/${encodeURIComponent(partyId)}`);
      if (ticket !== partyTicket.current) return;
      const next = body.party || body;
      setParty(next);
      setMembers(next.members || []);
      setViewerId(body?.viewer_id ?? next?.viewer_id ?? null);
      setPartyBoard(Array.isArray(body?.leaderboard) ? body.leaderboard : []);
      setSpectatorOn(!!next?.spectator_link?.enabled);
      const engine = next.stack?.engine_stack_id;
      if (engine) setStackId(String(engine));
      const codes = (next.stack?.frame_warnings || []).map((item: { code?: string }) => item.code).filter((code: string | undefined): code is string => !!code);
      setWarningCodes([...new Set(codes)] as string[]);
    } catch { /* telemetry still paints the room */ }
  }, [partyId]);

  useEffect(() => {
    void loadParty();
    const timer = setInterval(() => void loadParty(), 10000);
    return () => clearInterval(timer);
  }, [loadParty]);

  useEffect(() => {
    let stop = false;
    async function beat() {
      try {
        await api(`/api/parties/${encodeURIComponent(partyId)}/heartbeat`, { method: "POST", body: JSON.stringify({}) });
        await api(`/api/parties/${encodeURIComponent(partyId)}/failover`);
        if (!stop) await loadParty();
        if (party?.my_role === "co-host" || party?.is_host) {
          await api(`/api/parties/${encodeURIComponent(partyId)}/replica`);
        }
      } catch { /* the live poll still paints the room */ }
    }
    void beat();
    const timer = setInterval(() => { if (!stop) void beat(); }, 8000);
    return () => { stop = true; clearInterval(timer); };
  }, [partyId, party?.my_role, party?.is_host]);

  useEffect(() => {
    let stop = false;
    const loadScores = () => api(`/api/parties/${encodeURIComponent(partyId)}/leaderboard`).then((body) => {
      if (!stop) setScores(Array.isArray(body?.rows) ? body.rows : []);
    }).catch(() => { if (!stop) setScores([]); });
    void loadScores();
    const timer = setInterval(() => void loadScores(), 15000);
    return () => { stop = true; clearInterval(timer); };
  }, [partyId]);

  useEffect(() => {
    if (tab !== "timeline") return undefined;
    let stop = false;
    async function loadTimeline() {
      setTimelineLoading(true);
      try {
        const body = await api(`/api/parties/${encodeURIComponent(partyId)}/timeline`);
        if (!stop) setTimeline(body);
      } catch {
        if (!stop) setTimeline({ empty: true, rigs: [], filters: [], frame_count: 0 });
      } finally {
        if (!stop) setTimelineLoading(false);
      }
    }
    void loadTimeline();
    const timer = setInterval(() => void loadTimeline(), 8000);
    return () => { stop = true; clearInterval(timer); };
  }, [partyId, tab]);

  useEffect(() => {
    let live = true;
    api("/api/me/rigs").then(async (body) => {
      const rigs = body?.rigs || [];
      if (live) setMyRigs(rigs);
      const rig = rigs.find((row: { is_default?: boolean; id?: number }) => row.is_default) || rigs[0];
      if (!rig?.id) { if (live) setSavedKinds([]); return; }
      const saved = await api(calibrationEndpoint(rig.id));
      if (!live) return;
      const kinds = [...new Set((saved?.selections ?? []).map((row: { kind?: string }) => row.kind).filter((kind: string | undefined): kind is string => !!kind))] as string[];
      setSavedKinds(kinds);
    }).catch(() => { if (live) setSavedKinds([]); });
    return () => { live = false; };
  }, [partyId]);

  useEffect(() => {
    if (!host) return undefined;
    let stop = false;
    async function loadDisk() {
      try {
        const body = await api("/host/api/status");
        if (stop) return;
        if (typeof body?.storage?.used_bytes === "number") setDiskUsed(body.storage.used_bytes);
        if (typeof body?.storage?.free_bytes === "number") setDiskFree(body.storage.free_bytes);
      } catch { /* the party feed still paints the room */ }
    }
    void loadDisk();
    const timer = setInterval(loadDisk, 15000);
    return () => { stop = true; clearInterval(timer); };
  }, [host]);

  useEffect(() => {
    if ((!showFrames && !showFov) || !partyId) return undefined;
    let stop = false;
    async function loadSky() {
      try {
        const body = await api(`/api/parties/${encodeURIComponent(partyId)}/sky`);
        if (!stop) setSky(body);
      } catch { if (!stop) setSky(null); }
    }
    void loadSky();
    const timer = setInterval(loadSky, 8000);
    return () => { stop = true; clearInterval(timer); };
  }, [showFrames, showFov, partyId]);

  useEffect(() => {
    if (!chatOpen) return undefined;
    let stop = false;
    async function loadChat() {
      try {
        const body = await api(`/api/parties/${encodeURIComponent(partyId)}/chat`);
        if (!stop) setChat(body.messages || []);
      } catch { /* chat stays as it was */ }
    }
    void loadChat();
    const timer = setInterval(loadChat, 4000);
    return () => { stop = true; clearInterval(timer); };
  }, [chatOpen, partyId]);

  useEffect(() => {
    if (!stackId) return undefined;
    let stop = false;
    const controller = new AbortController();
    async function loadView() {
      const displayUrl = lookPreview || party?.stack?.display_preview_url || null;
      if (!processed && stackView === "global" && displayUrl) {
        try {
          const server = await getServer();
          const token = await getToken();
          const headers = new Headers();
          if (token) headers.set("Authorization", `Bearer ${token}`);
          const target = displayUrl.startsWith("blob:") || displayUrl.startsWith("data:") ? displayUrl : server + displayUrl;
          const response = await fetch(target, { ...fetchCredentials(), headers, signal: controller.signal });
          if (stop || !response.ok) return;
          const blob = await response.blob();
          const url = URL.createObjectURL(blob);
          if (imageUrlRef.current && imageUrlRef.current !== lookPreview) URL.revokeObjectURL(imageUrlRef.current);
          imageUrlRef.current = url;
          setImageUrl(url);
          setBanner("");
          setError("");
        } catch (failure) {
          if (!stop && (failure as Error).name !== "AbortError") setError("The view could not be loaded.");
        }
        return;
      }
      let enhanceUrl: string | null = null;
      if (processed) {
        try {
          const state = await api(`/api/stacks/${stackId}/enhance`);
          enhanceUrl = state.preview?.url || null;
        } catch { enhanceUrl = null; }
      }
      const request = viewRequest(stackId!, stackView, personal, processed, enhanceUrl);
      if (!request.ready || !request.url) {
        if (!stop) {
          setBanner(request.reason === "not-processed" ? "Not processed yet." : "Select a rig, filter and channel.");
          if (request.reason === "select-rig-filter-channel") {
            try {
              const catalog = await api(request.url!);
              if (!stop) setMasters(catalog.masters || []);
            } catch { /* the pickers stay empty */ }
          }
        }
        return;
      }
      try {
        const server = await getServer();
        const token = await getToken();
        const headers = new Headers();
        if (token) headers.set("Authorization", `Bearer ${token}`);
        const response = await fetch(server + request.url, { ...fetchCredentials(), headers, signal: controller.signal });
        const fallback = response.headers.get("X-Party-View-Fallback");
        const type = response.headers.get("content-type");
        const detail = type?.includes("json") ? JSON.stringify(await response.clone().json()) : "";
        const reading = interpretView(response.status, type, fallback, detail);
        if (stop) return;
        setBanner(reading.message || "");
        if (!reading.ok) {
          if (reading.catalog) return;
          setError(reading.message || "");
          return;
        }
        if (reading.catalog) {
          const body = await response.json();
          setMasters(body.masters || []);
          return;
        }
        const nextRevision = Number(response.headers.get("X-Stack-Revision") || telemetry?.preview?.version || 0);
        if (!keepRevision(revisionRef.current, Number.isFinite(nextRevision) ? nextRevision : 0)) return;
        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        if (imageUrlRef.current) URL.revokeObjectURL(imageUrlRef.current);
        imageUrlRef.current = url;
        revisionRef.current = nextRevision;
        setRevision(nextRevision);
        setImageUrl(url);
        setError("");
      } catch (failure) {
        if (!stop && (failure as Error).name !== "AbortError") setError("The view could not be loaded.");
      }
    }
    void loadView();
    const timer = setInterval(loadView, 5000);
    return () => { stop = true; controller.abort(); clearInterval(timer); };
  }, [stackId, stackView, processed, personal.rig, personal.filter, personal.channel, telemetry?.preview?.version, lookPreview, party?.stack?.display_preview_url]);

  useEffect(() => () => { if (imageUrlRef.current) URL.revokeObjectURL(imageUrlRef.current); }, []);

  useEffect(() => {
    const node = stage.current;
    if (!node) return undefined;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const factor = event.deltaY > 0 ? 0.9 : 1.1;
      setZoom((current) => ({ ...current, scale: Math.min(8, Math.max(1, current.scale * factor)) }));
    };
    node.addEventListener("wheel", onWheel, { passive: false });
    return () => node.removeEventListener("wheel", onWheel);
  }, []);

  function onDrag(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.buttons !== 1 || zoom.scale <= 1) return;
    setZoom((current) => ({ ...current, x: current.x + event.movementX, y: current.y + event.movementY }));
  }

  async function sendChat(event: FormEvent) {
    event.preventDefault();
    const body = draft.trim();
    if (!body) return;
    try {
      await api(`/api/parties/${encodeURIComponent(partyId)}/chat`, { method: "POST", body: JSON.stringify({ body }) });
      setDraft("");
      const next = await api(`/api/parties/${encodeURIComponent(partyId)}/chat`);
      setChat(next.messages || []);
    } catch {
      setError("The message was not sent.");
    }
  }

  async function saveGoals(rigId: number, form: HTMLFormElement) {
    const goals: Record<string, number | null> = {};
    for (const input of form.querySelectorAll("input")) {
      if (!input.name) continue;
      const hours = Number(input.value);
      goals[input.name] = input.value === "" || !Number.isFinite(hours) ? null : hours;
    }
    try {
      await api(`/api/parties/${encodeURIComponent(partyId)}/filter-goals`, { method: "PUT", body: JSON.stringify({ rig_id: rigId, goals }) });
      void loadTelemetry();
    } catch {
      setError("Could not save filter goals.");
    }
  }

  async function togglePause() {
    const paused = !telemetry?.preview?.paused;
    try {
      await api("/host/api/party/preview", { method: "POST", body: JSON.stringify({ paused }) });
      void loadTelemetry();
    } catch {
      setError("Pause preview is available on the host.");
    }
  }

  async function chooseFeed(id: number) {
    try {
      await api(`/api/parties/${id}/ingest`, { method: "POST" });
      void loadParty();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not choose the party.");
    }
  }

  async function closeParty() {
    setLifecycleBusy(true);
    setError("");
    try {
      const body = await api(`/api/parties/${encodeURIComponent(partyId)}/end`, { method: "POST" });
      partyTicket.current += 1;
      setParty((current: typeof party) => partyAfterLifecycle(current, body));
      setConfirmClose(false);
      document.querySelector("details.sb-live-more")?.removeAttribute("open");
      void loadParty();
      void loadTelemetry();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not close the party.");
    } finally {
      setLifecycleBusy(false);
    }
  }

  async function reopenParty() {
    setLifecycleBusy(true);
    setError("");
    try {
      const body = await api(`/api/parties/${encodeURIComponent(partyId)}/reopen`, { method: "POST" });
      partyTicket.current += 1;
      setParty((current: typeof party) => partyAfterLifecycle(current, body));
      void loadParty();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not reopen the party.");
    } finally {
      setLifecycleBusy(false);
    }
  }

  async function sendInvite() {
    try {
      const created = await api("/host/api/party/invite", { method: "POST", body: JSON.stringify({ label: "Guest", max_uses: 8 }) });
      const link = created.links?.[0] || created.token || "";
      setInvite(link ? `Invite ready` : "Invite created");
    } catch {
      setError("Invite is available on the host.");
    }
  }

  async function copySpectatorLink() {
    try {
      let status = await api(`/api/parties/${encodeURIComponent(partyId)}/spectator-link`) as SpectatorLinkStatus;
      if (!status?.enabled) {
        status = await api(`/api/parties/${encodeURIComponent(partyId)}/spectator-link`, { method: "POST" }) as SpectatorLinkStatus;
      }
      const token = status.token || "";
      const url = status.url || (token ? spectatorWatchUrl(await getServer(), token) : "");
      if (!url) throw new Error("Spectator link is unavailable.");
      if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) await navigator.clipboard.writeText(url);
      setSpectatorOn(true);
      setInvite("Spectator link copied");
      setError("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not copy the spectator link.");
    }
  }

  async function revokeSpectatorLink() {
    try {
      await api(`/api/parties/${encodeURIComponent(partyId)}/spectator-link`, { method: "DELETE" });
      setSpectatorOn(false);
      setQrUrl("");
      setQrRevoked(true);
      setInvite("Spectator link revoked");
      setError("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not revoke the spectator link.");
    }
  }

  async function ensureSpectatorUrl(): Promise<string> {
    let status = await api(`/api/parties/${encodeURIComponent(partyId)}/spectator-link`) as SpectatorLinkStatus;
    if (!status?.enabled) {
      status = await api(`/api/parties/${encodeURIComponent(partyId)}/spectator-link`, { method: "POST" }) as SpectatorLinkStatus;
    }
    const url = walkupWatchUrl(await getServer(), status);
    if (!url) throw new Error("Spectator link is unavailable.");
    setSpectatorOn(true);
    setQrUrl(url);
    setQrRevoked(false);
    return url;
  }

  async function openWalkupQr() {
    try {
      await ensureSpectatorUrl();
      setQrOpen(true);
      setError("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not open the walk-up QR.");
    }
  }

  async function copyWalkupLink() {
    try {
      const url = qrUrl || await ensureSpectatorUrl();
      if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) await navigator.clipboard.writeText(url);
      setInvite("Spectator link copied");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not copy the spectator link.");
    }
  }

  async function rotateSpectatorLink() {
    try {
      const status = await api(`/api/parties/${encodeURIComponent(partyId)}/spectator-link/rotate`, { method: "POST" }) as SpectatorLinkStatus;
      const url = walkupWatchUrl(await getServer(), status);
      setSpectatorOn(!!status?.enabled);
      setQrUrl(url);
      setQrRevoked(!url);
      setInvite("Spectator link rotated");
      setError("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not rotate the spectator link.");
    }
  }

  useEffect(() => {
    if (!qrOpen || !party?.is_host) return;
    let stop = false;
    async function syncQr() {
      try {
        const status = await api(`/api/parties/${encodeURIComponent(partyId)}/spectator-link`) as SpectatorLinkStatus;
        if (stop) return;
        if (!status?.enabled) {
          setSpectatorOn(false);
          setQrUrl("");
          setQrRevoked(true);
          return;
        }
        const url = walkupWatchUrl(await getServer(), status);
        setSpectatorOn(true);
        setQrUrl(url);
        setQrRevoked(!url);
      } catch { /* keep the last QR until the next poll */ }
    }
    void syncQr();
    const timer = setInterval(() => void syncQr(), 2000);
    return () => { stop = true; clearInterval(timer); };
  }, [qrOpen, party?.is_host, partyId]);

  const closed = party?.status === "closed" || party?.state === "ended";
  const me = viewerId == null ? undefined : members.find((m: any) => String(m.id) === String(viewerId));
  const myBoardCount = partyBoard.find((row) => row.display_name && me?.display_name && row.display_name === me.display_name)?.sub_count ?? null;
  const isMember = !!party?.is_member;
  const spectator = party?.my_role === "spectator";
  const watchActive = asiairState.watch?.status === "watching" && asiairState.watch.partyId === String(partyId);
  const warning = contributeWarning({
    signedIn: !!party && party.viewer_signed_in !== false,
    isMember,
    spectator,
    closed,
    partyHasMySubs: partyHasMemberSubs(me as { last_sub_at?: string | null } | undefined, myBoardCount),
    rigConnected: rigIsConnected(asiairState.phase, watchActive),
  });
  const canCollect = !!party && isMember && !spectator && !closed;
  const collectHref = { pathname: "/asiair", params: { party: String(partyId), name: party?.stack?.name || party?.name || "Star Party stack" } } as const;
  const contributeBlock = warning.show ? (
    <div className="sb-contribute-warning" role="alert" data-testid="contribute-warning" aria-label={warning.title + ". " + warning.body}>
      <strong data-testid="contribute-warning-title">{warning.title}</strong>
      <p data-testid="contribute-warning-body">{warning.body}</p>
      {canCollect && <Link className="sb-button sb-primary" href={collectHref} data-testid="collect-images">{COLLECT_IMAGES_LABEL}</Link>}
      {canCollect && <p className="sb-contribute-howto" data-testid="collect-images-howto">{COLLECT_IMAGES_HOWTO}</p>}
    </div>
  ) : canCollect ? (
    <div className="sb-contribute-cta">
      <Link className="sb-button sb-primary" href={collectHref} data-testid="collect-images">{COLLECT_IMAGES_LABEL}</Link>
      <span className="sb-contribute-howto" data-testid="collect-images-howto">{COLLECT_IMAGES_HOWTO}</span>
    </div>
  ) : null;
  const live = showLivePill(party);
  const spectatorRole = party?.my_role || (party?.is_host ? "host" : null);
  const plain = usePlainLanguage(spectatorRole);
  const guide = targetBlurb(party?.target?.name || telemetry?.party?.target);
  const showSpectatorGuide = spectatorRole === "spectator" || plain.enabled;
  const canClose = !!party && !closed && (party.is_host || party.my_role === "co-host" || !!party.rights?.end);
  const machineHost = host && !!party?.is_host;
  const feedLine = ingestPrompt(party);
  const fill = framesFillLayout(box.w, box.h, { chat: chatOpen, list: tab === "frames" && listOpen });
  const pickBadges = savedPickBadges(savedKinds);
  const coordinateWarning = coordinateWarningLabel(warningCodes);
  const telemetryForView = diskUsed == null || telemetry == null ? telemetry : {
    ...telemetry,
    storage: { ...(telemetry.storage || {}), used_bytes: diskUsed, free_bytes: diskFree ?? telemetry.storage?.free_bytes },
  };
  const view = dashboardState(telemetryForView, host || party?.is_acting_host ? "host" : "joiner", new Date(), { closed, members });
  const bannerText = failoverBanner(party);
  async function setMemberRole(memberId: string, role: "co-host" | "contributor") {
    try {
      await api(`/api/parties/${encodeURIComponent(partyId)}/members/${encodeURIComponent(memberId)}/role`, {
        method: "POST",
        body: JSON.stringify(role === "co-host" ? promoteBody() : demoteBody()),
      });
      await loadParty();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not change that role.");
    }
  }
  const stale = telemetryStale(telemetry?.preview);
  const frames = sky ? frameFootprints(sky) : [];
  const fovFrames = sky ? fovFootprints(sky) : [];
  const overlay = [...(showFov ? fovFrames : []), ...(showFrames ? frames : [])];
  const colors = assignColors(overlay.map(frameKey));
  const field = fieldSize(overlay.length ? overlay : frames);
  const overlap = sky?.center && overlay.length >= 2 ? overlapIntersection(overlay.filter((frame) => !hidden.includes(frameKey(frame))), sky.center.ra, sky.center.dec) : null;
  const selectedFrame = frames.find((frame) => frameKey(frame) === selected) || null;
  const selectedStats = view.rigs.find((rig) => selectedFrame && (rig.id === selectedFrame.member || rig.name === selectedFrame.name));
  const rigOptions = unique(masters.map((row) => row.rig));
  const filterOptions = unique(masters.filter((row) => !personal.rig || row.rig === personal.rig).map((row) => row.filter));
  const channelOptions = unique(masters.filter((row) => (!personal.rig || row.rig === personal.rig) && (!personal.filter || row.filter === personal.filter)).map((row) => row.channel));

  return (
    <main className={tab === "frames" ? "sb-page sb-live sb-live-fill sb-frames-fill" : tab === "dashboard" ? "sb-page sb-live sb-live-fill og-live-page" : "sb-page sb-live sb-live-fill"} data-testid={tab === "frames" ? FRAMES_FILL_LAYOUT : "starboard-live"} data-frames-mode={fill.mode}>
      {tab !== "dashboard" && <header className="sb-live-head sb-live-chrome">
        <div className="sb-live-title">
          <h1>{view.name} {closed ? <span className="sb-closed" data-testid="party-closed-label">Closed</span> : live && <span className="sb-live-pill" data-testid="live-badge">Live</span>}</h1>
          {closed ? (
            <p data-testid="party-closed-state">
              {party?.close_reason === "inactivity" ? "Closed for inactivity. " : "Closed. "}
              {party?.closed_at ? `Ended ${formatPartyTime(party.closed_at)}. ` : ""}
              Stacks, frames, and member data are kept.
              {party?.can_reopen ? <button type="button" className="sb-button" data-testid="reopen-party" disabled={lifecycleBusy} onClick={() => void reopenParty()}>Reopen party</button> : null}
            </p>
          ) : <p>{view.title}{revision != null ? ` · v${revision}` : ""}{stale ? " · preview is stale" : ""}</p>}
          {closed ? <StarboardFinalMasters party={party} /> : null}
        </div>
        <div className="sb-live-bar">
          <div className="sb-live-tabs" role="tablist">
            {TABS.map((item) => (
              <button key={item} type="button" role="tab" aria-selected={tab === item} data-testid={`live-tab-${item}`} className="sb-button" onClick={() => setTab(item)}>{item[0].toUpperCase() + item.slice(1)}</button>
            ))}
          </div>
          {nightOn ? <button type="button" className="sb-button" data-testid="canvas-color-toggle" aria-pressed={inspectColor} onClick={() => {
              const next = !inspectColor;
              writeCanvasColorPref(webStore(), next);
              applyNightClass(document.documentElement, true, next);
              setInspectColor(next);
            }}>{inspectColor ? "Red canvas" : "Inspect color"}</button> : null}
          {tab === "frames" ? <div className="sb-live-tools">
            {(["global", "personal", "coverage"] as const).map((item) => (
              <button key={item} type="button" className="sb-button" aria-pressed={stackView === item} onClick={() => setStackView(item)}>{item[0].toUpperCase() + item.slice(1)}</button>
            ))}
            <button type="button" className="sb-button" aria-pressed={!processed} onClick={() => setProcessed(false)}>Raw</button>
            <button type="button" className="sb-button" aria-pressed={processed} onClick={() => setProcessed(true)}>Processed</button>
            <LiveAnnotationsToggle enabled={showLabels} onToggle={toggleLabels} night={nightOn} compact />
          </div> : null}
          <button type="button" className="sb-button" data-testid="live-chat-toggle" aria-expanded={chatOpen} onClick={() => { setChatOpen(!chatOpen); setLookClose((n) => n + 1); }}>Chat</button>
          {party?.is_host ? <button type="button" className="sb-button" data-testid="walkup-qr-open" onClick={() => void openWalkupQr()}>{WALKUP_QR_LABEL}</button> : null}
          <button type="button" className="sb-button sb-theater-trigger" data-testid="live-open-theater" aria-label="Enter Theater Mode" onClick={theater.enter}>Theater</button>
          <LiveMorePanel>
              <span className="sb-chip">{view.onlineLabel} online</span>
              {canClose && <button type="button" className="sb-button" data-testid="close-party" onClick={() => setConfirmClose(true)}>Close party</button>}
              {machineHost && <button type="button" className="sb-button" data-testid="live-pause" onClick={() => void togglePause()}>{telemetry?.preview?.paused ? "Resume preview" : "Pause preview"}</button>}
              {machineHost && <button type="button" className="sb-button sb-primary" data-testid="live-invite" onClick={() => void sendInvite()}>Invite</button>}
              {party?.is_host && <button type="button" className="sb-button" data-testid="walkup-qr-more" onClick={() => void openWalkupQr()}>{WALKUP_QR_LABEL}</button>}
              {party?.is_host && <button type="button" className="sb-button" data-testid="spectator-copy" onClick={() => void copySpectatorLink()}>{SPECTATOR_COPY}</button>}
              {party?.is_host && spectatorOn && <button type="button" className="sb-button" data-testid="spectator-revoke" onClick={() => void revokeSpectatorLink()}>{SPECTATOR_REVOKE}</button>}
              <Link className="sb-button" href="/asiair">Add subs</Link>
              {machineHost && <button type="button" className="sb-button" data-testid="live-status" aria-expanded={statusOpen} onClick={() => setStatusOpen(!statusOpen)}>Status</button>}
              <button type="button" className="sb-button" aria-expanded={listOpen} onClick={() => setListOpen(!listOpen)}>Frame list</button>
              <button type="button" className="sb-button" aria-pressed={showFov} onClick={() => setShowFov(!showFov)} data-testid="live-toggle-fov">FOV</button>
              <button type="button" className="sb-button" aria-pressed={showFrames} onClick={() => setShowFrames(!showFrames)} data-testid="live-toggle-frames">Frames</button>
              <PartyCalibrationStarboard calibration={party?.party_calibration} />
              {closed ? <NightEmergenceExport partyId={partyId} targetName={party?.target?.name || party?.name} compact /> : null}
          </LiveMorePanel>
        </div>
      </header>}
      {invite && <p role="status">{invite}</p>}
      {feedLine && (
        <div className="sb-feed-choice" data-testid="ingest-selector">
          <p>{feedLine}</p>
          {(party?.ingest_choices || []).map((choice: { id: number; name: string; selected?: boolean }) => (
            <button key={choice.id} type="button" className="sb-button" data-testid={`ingest-choice-${choice.id}`} aria-pressed={!!choice.selected} onClick={() => void chooseFeed(choice.id)}>
              {choice.selected ? "Feeding · " : ""}{choice.name}
            </button>
          ))}
        </div>
      )}
      {party?.frames_held_notice ? <p className="sb-held-notice" data-testid="frames-held-notice">{party.frames_held_notice}</p> : null}
      {tab !== "dashboard" ? contributeBlock : null}
      {bannerText && tab !== "dashboard" ? <p className="sb-failover-banner" data-testid="failover-banner" role="status">{bannerText}</p> : null}
      {party?.failover?.you_can_handback ? <p className="sb-failover-banner" data-testid="handback-banner"><button type="button" className="sb-button" data-testid="handback-host" onClick={() => void api(`/api/parties/${encodeURIComponent(partyId)}/handback`, { method: "POST" }).then(() => loadParty())}>Primary host is back — reclaim the party</button></p> : null}
      {party?.failover?.you_can_take_over ? <p className="sb-failover-banner"><button type="button" className="sb-button" data-testid="takeover-party" onClick={() => void api(`/api/parties/${encodeURIComponent(partyId)}/failover`, { method: "POST", body: JSON.stringify({}) }).then(() => loadParty())}>Take over as co-host</button></p> : null}
      {confirmClose && (
        <div className="sb-close-layer" data-testid="close-confirm">
          <div className="sb-close-dialog" role="dialog" aria-labelledby="close-title">
            <h2 id="close-title">Close this party?</h2>
            <p>It leaves the live list and stops taking joins and subs. Stacks, frames, final images, and member data stay.</p>
            <div className="sb-row">
              <button type="button" className="sb-button" data-testid="close-cancel" onClick={() => setConfirmClose(false)}>Keep it open</button>
              <button type="button" className="sb-button sb-primary" data-testid="close-confirm-yes" disabled={lifecycleBusy} onClick={() => void closeParty()}>{lifecycleBusy ? "Closing…" : "Close party"}</button>
            </div>
          </div>
        </div>
      )}
      {stackView === "personal" && (
        <div className="sb-live-tools sb-live-picks">
            <select aria-label="Rig" value={personal.rig} onChange={(event) => setPersonal({ ...personal, rig: event.target.value, filter: "", channel: "" })}>
              <option value="">Rig</option>
              {rigOptions.map((option) => <option key={option}>{option}</option>)}
            </select>
            <select aria-label="Filter" value={personal.filter} onChange={(event) => setPersonal({ ...personal, filter: event.target.value, channel: "" })}>
              <option value="">Filter</option>
              {filterOptions.map((option) => <option key={option}>{option}</option>)}
            </select>
            <select aria-label="Channel" value={personal.channel} onChange={(event) => setPersonal({ ...personal, channel: event.target.value })}>
              <option value="">Channel</option>
              {channelOptions.map((option) => <option key={option}>{option}</option>)}
            </select>
        </div>
      )}
      {tab !== "dashboard" && banner ? <p role="status">{banner}</p> : null}
      {error && tab !== "dashboard" ? <p role="alert">{error}</p> : null}
      {tab === "frames" && (
        <div className="sb-cal-bar" data-testid={STARBOARD_SAVED_PICKS}>
          <strong data-testid="live-cal-t1">Your rig</strong>
          <span data-testid="saved-pick-badges">
            {showsUncalibratedBadge(pickBadges.map((badge) => badge.label)) ? (
              <button type="button" className="sb-uncal-badge" data-testid="uncalibrated-badge" onClick={() => setUncalOpen(true)}>{UNCALIBRATED_BADGE}</button>
            ) : pickBadges.map((badge) => badge.label).join(" · ")}
          </span>
          {coordinateWarning && <span className="sb-warn-chip" data-testid={COORDINATES_MISSING_WARNING}>{coordinateWarning}</span>}
        </div>
      )}
      {tab === "frames" && (
        <StarboardLook
          stackId={stackId}
          canEdit={!!party?.is_host}
          initial={party?.stack?.display_look}
          onPreview={setLookPreview}
          closeSignal={lookClose}
        />
      )}
      {tab === "dashboard" && closed ? <StarboardFinalMasters party={party} /> : null}
      {closed ? <StarboardRecap partyId={String(partyId)} closed={closed} targetName={party?.target?.name || party?.name} /> : null}
      {tab === "dashboard" && (
        <LiveDashboard
          view={view}
          loading={telemetry == null && !error}
          error={error}
          imageUrl={imageUrl}
          stack={party?.stack}
          darkSkyUrl={darkSkyLiveUrl("", stackId, telemetry?.preview?.version, party?.stack?.preview_url)}
          emptyState={contributeBlock}
          live={live && !closed}
          closed={closed}
          width={box.w}
          processed={processed}
          chatOpen={chatOpen}
          setChatOpen={setChatOpen}
          chat={chat}
          draft={draft}
          setDraft={setDraft}
          send={sendChat}
          onChatFocus={() => setLookClose((n) => n + 1)}
          liveTime={liveTimeLabel(party?.created_at || telemetry?.party?.created_at, new Date(), live && !closed)}
          participants={members.length ? new Set(members.map((m: any) => String(m.id))).size : Math.max(telemetry?.members?.length || 0, view.rigs.filter((rig) => !rig.departed).length)}
          showStart={machineHost}
          onStart={() => { if (telemetry?.preview?.paused) void togglePause(); else router.push("/asiair"); }}
          onLive={() => setTab("dashboard")}
          onTimeline={() => setTab("timeline")}
          onReopen={() => void reopenParty()}
          stackHint={banner}
          calibration={party?.party_calibration ? <PartyCalibrationStarboard calibration={party.party_calibration} /> : null}
          failoverBanner={bannerText}
          canManageCohost={!!party?.is_host}
          onPromote={(memberId) => void setMemberRole(memberId, "co-host")}
          onDemote={(memberId) => void setMemberRole(memberId, "contributor")}
          plainLanguage={plain.enabled}
          showPlainToggle={plain.showToggle}
          onTogglePlainLanguage={plain.setEnabled}
          targetBlurb={showSpectatorGuide ? guide.blurb : null}
          liveExplainer={guide.explainer}
          scores={scores}
          partyId={String(partyId)}
          pinRole={party?.my_role || (party?.is_host ? "host" : "contributor")}
          canModeratePins={!!party?.is_host || party?.my_role === "co-host"}
          onWalkupQr={party?.is_host ? () => void openWalkupQr() : undefined}
          onTheater={theater.enter}
          gear={machineHost ? <StarboardLook stackId={stackId} canEdit={!!party?.is_host} initial={party?.stack?.display_look} onPreview={setLookPreview} closeSignal={lookClose} /> : <p>Look controls stay with the host.</p>}
          more={<>
            <Link href={`/party/leaderboard?party=${encodeURIComponent(partyId)}`}>Leaderboard</Link>
            <button type="button" data-testid="live-tab-frames" onClick={() => setTab("frames")}>Frames</button>
            {myRigs.length ? myRigs.map((rig) => {
              const saved = (telemetry?.filter_goals || []).find((row) => String(row.rig_id) === String(rig.id))?.goals || {};
              const shooting = (telemetry?.array || []).find((row) => String(row.rig_id) === String(rig.id))?.filter;
              const rigFilters = [rig.filter?.model, shooting, rig.camera?.color === "osc" ? "OSC / no filter" : ""].filter((name): name is string => !!name && name !== "—");
              const fields = goalFields(rigFilters, Object.keys(saved));
              return (
                <form key={`${rig.id}:${fields.map((name) => saved[name] ?? "").join("|")}`} data-testid="filter-goals" onSubmit={(event) => { event.preventDefault(); void saveGoals(rig.id, event.currentTarget); }}>
                  <p className="sb-goal-title">{rig.name || "Rig"} goals (hours)</p>
                  {fields.map((name) => {
                    const label = goalLabel(name);
                    return (
                      <label key={name} className="sb-goal-label" title={label.title}><span>{label.text}</span><input name={name} inputMode="decimal" defaultValue={saved[name] ?? ""} aria-label={`${rig.name || "Rig"} ${name} goal hours`} /></label>
                    );
                  })}
                  <button type="submit">Save goals</button>
                </form>
              );
            }) : <p>Add a rig to set a goal.</p>}
            {(["global", "personal", "coverage"] as const).map((item) => (
              <button key={item} type="button" aria-pressed={stackView === item} onClick={() => setStackView(item)}>{item[0].toUpperCase() + item.slice(1)}</button>
            ))}
            <button type="button" aria-pressed={!processed} onClick={() => setProcessed(false)}>Raw</button>
            <button type="button" aria-pressed={processed} onClick={() => setProcessed(true)}>Processed</button>
            <button type="button" onClick={() => setChatOpen(true)}>Chat</button>
            {canClose && <button type="button" data-testid="close-party" onClick={() => setConfirmClose(true)}>Close party</button>}
            {machineHost && <button type="button" data-testid="live-pause" onClick={() => void togglePause()}>{telemetry?.preview?.paused ? "Resume preview" : "Pause preview"}</button>}
            {machineHost && <button type="button" data-testid="live-invite" onClick={() => void sendInvite()}>Invite</button>}
            {party?.is_host && <button type="button" data-testid="walkup-qr-more" onClick={() => void openWalkupQr()}>{WALKUP_QR_LABEL}</button>}
            {party?.is_host && <button type="button" data-testid="spectator-copy" onClick={() => void copySpectatorLink()}>{SPECTATOR_COPY}</button>}
            {party?.is_host && spectatorOn && <button type="button" data-testid="spectator-revoke" onClick={() => void revokeSpectatorLink()}>{SPECTATOR_REVOKE}</button>}
            <Link href="/asiair">Add subs</Link>
            {machineHost && <button type="button" data-testid="live-status" aria-expanded={statusOpen} onClick={() => setStatusOpen(!statusOpen)}>Status</button>}
            <button type="button" aria-expanded={listOpen} onClick={() => setListOpen(!listOpen)}>Frame list</button>
            <button type="button" aria-pressed={showFov} onClick={() => openOverlay("fov")} data-testid="live-toggle-fov">FOV</button>
            <button type="button" aria-pressed={showFrames} onClick={() => openOverlay("frames")} data-testid="live-toggle-frames">Frames</button>
            {party?.can_reopen ? <button type="button" data-testid="reopen-party" disabled={lifecycleBusy} onClick={() => void reopenParty()}>Reopen party</button> : null}
          </>}
        />
      )}
      <WalkupQrModal
        open={qrOpen}
        url={qrUrl}
        targetName={party?.target?.name || telemetry?.party?.target || party?.name}
        night={nightOn}
        revoked={qrRevoked}
        onClose={() => setQrOpen(false)}
        onCopy={() => void copyWalkupLink()}
        onRotate={() => void rotateSpectatorLink()}
      />
      {uncalOpen && (
        <div className="sb-close-layer" data-testid="uncalibrated-help">
          <div className="sb-close-dialog" role="dialog" aria-labelledby="uncal-title">
            <h2 id="uncal-title">{UNCALIBRATED_BADGE}</h2>
            <p data-testid="uncalibrated-explain">{UNCALIBRATED_EXPLAIN}</p>
            <div className="sb-row">
              <button type="button" className="sb-button" onClick={() => setUncalOpen(false)}>Close</button>
              <button type="button" className="sb-button sb-primary" data-testid="uncalibrated-add-calibration" onClick={() => { setUncalOpen(false); router.push("/asiair"); }}>{ADD_CALIBRATION_FRAMES}</button>
            </div>
          </div>
        </div>
      )}
      {tab !== "dashboard" && <div className={`sb-live-layout ${fill.mode === "side" ? "sb-frames-side" : "sb-frames-stack"}`}>
        <section className="sb-frames-main">
          {tab === "timeline" && <p className="sb-party-card-meta">Exposure bars use the frames this party has already received.</p>}
          {tab === "frames" && (
            <div ref={stage} className="sb-live-stage sb-frames-picture" data-testid="live-stage" onPointerMove={onDrag}>
              <LiveCompareLayer stack={party?.stack} server="" width={fill.imageWidth} height={fill.imageHeight} />
              {imageUrl ? (
                <div className="sb-live-transform" style={{ transform: `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.scale})` }}>
                  <CrossfadeStackPicture src={imageUrl} alt="Live stack" testID="live-image" onReady={() => { const img = stage.current?.querySelector("img"); if (img) setNatural({ w: img.naturalWidth || 1000, h: img.naturalHeight || 1000 }); }} />
                  <LiveAnnotationsOverlay stackId={stackId} enabled={showLabels} night={nightOn} width={natural.w} height={natural.h} version={revision} />
                  {(showFrames || showFov) && field && sky?.center && (
                    <svg viewBox={`0 0 ${natural.w} ${natural.h}`} className="sb-live-overlay" aria-hidden={!(showFrames || showFov)}>
                      {overlap?.corners?.length ? (
                        <polygon
                          data-testid="live-overlap"
                          points={framePixels(overlap.corners, sky.center.ra, sky.center.dec, natural.w, natural.h, field.w, field.h, 0).map((point) => point.join(",")).join(" ")}
                          fill="rgba(255,255,255,0.22)" stroke="rgba(255,255,255,0.7)" strokeWidth={1} />
                      ) : null}
                      {(() => { const placedLabels: Array<[number, number]> = []; return overlay.filter((frame) => !hidden.includes(frameKey(frame))).map((frame) => {
                        const points = framePixels(frame.corners || [], sky.center!.ra, sky.center!.dec, natural.w, natural.h, field.w, field.h, 0);
                        const tag = points[0];
                        // Keep the label inside the SVG (baseline >= 12) and step it down when another
                        // footprint's label sits on the same spot (identical footprints).
                        const labelX = tag ? Math.max(4, tag[0] + 6) : 0;
                        let labelY = tag ? Math.max(12, tag[1] - 6) : 0;
                        if (tag) {
                          while (placedLabels.some(([px, py]) => Math.abs(px - labelX) < 40 && Math.abs(py - labelY) < 16)) labelY += 16;
                          placedLabels.push([labelX, labelY]);
                        }
                        return (
                          <g key={`${frame.source}-${frameKey(frame)}`}>
                            <polygon points={points.map((point) => point.join(",")).join(" ")}
                              fill="transparent" stroke={colors[frameKey(frame)]} strokeWidth={selected === frameKey(frame) ? 4 : 2}
                              strokeDasharray={frame.source === "solved" ? undefined : "6 4"}
                              onClick={() => setSelected(frameKey(frame))} />
                            {tag ? <text x={labelX} y={labelY} fill={colors[frameKey(frame)]} fontSize={14}>{frame.name || frame.member}{frame.source === "fov" ? " · FOV" : ""}</text> : null}
                          </g>
                        );
                      }); })()}
                    </svg>
                  )}
                </div>
              ) : <p>Waiting for the first preview.</p>}
              {imageUrl ? (
                <LiveImagePinsOverlay
                  partyId={String(partyId)}
                  role={party?.my_role || (party?.is_host ? "host" : "contributor")}
                  closed={party?.status === "closed"}
                  aspect={(natural.w || 1) / (natural.h || 1)}
                  view={{ scale: zoom.scale, x: zoom.x, y: zoom.y }}
                  canModerate={!!party?.is_host || party?.my_role === "co-host"}
                />
              ) : null}
            </div>
          )}
          {tab === "frames" && statusOpen && <p className="sb-frames-status" data-testid="frames-status">{view.onlineLabel} online · {view.integration} · {view.accepted} accepted · {view.rejected} rejected{view.lastRejectReason ? ` · ${view.lastRejectReason}` : ""}</p>}
          {tab === "frames" && <RejectedPanel rows={view.rejections.length ? view.rejections : ((party?.stack?.frame_notices || []) as RejectionNotice[])} />}
          {(showFrames || showFov) && listOpen && (
            <ul className="sb-live-legend" aria-label="Member frames">
              {overlay.map((frame) => {
                const key = frameKey(frame);
                const row = `${frame.source}-${key}`;
                return <li key={row}><label><input type="checkbox" checked={!hidden.includes(key)} onChange={() => setHidden(hidden.includes(key) ? hidden.filter((item) => item !== key) : [...hidden, key])} /><span style={{ color: colors[key] }}>{overlayLegendLabel(frame)}</span></label></li>;
              })}
            </ul>
          )}
          {selectedFrame && (
            <p data-testid="frame-detail">{selectedFrame.name || selectedFrame.member}: {selectedStats ? `${selectedStats.accepted} accepted · ${selectedStats.rejected} rejected · ${selectedStats.hoursAcc} h` : "No totals yet"}</p>
          )}
          {fill.mode === "bottom" && chatOpen && <ChatPanel messages={chat} draft={draft} setDraft={setDraft} send={sendChat} onFocus={() => setLookClose((n) => n + 1)} />}
          {tab === "timeline" && <ContributorTimeline data={timeline} loading={timelineLoading} />}
        </section>
        {fill.mode === "side" && chatOpen && <ChatPanel messages={chat} draft={draft} setDraft={setDraft} send={sendChat} onFocus={() => setLookClose((n) => n + 1)} />}
      </div>}
      <SubArrivalHost toast={arrival.toast} muted={arrival.muted} onMuted={arrival.setMuted} />
      <TheaterLiveView
        visible={theater.active}
        onClose={theater.exit}
        uri={imageUrl}
        title={view.title}
        live={live && !closed}
        subs={view.accepted}
        integration={view.integration}
        hudVisible={theater.hudVisible}
        hudPinned={theater.hudPinned}
        onActivity={theater.wake}
        onTogglePin={theater.toggleHudPin}
        calibration={party?.party_calibration ? "Party calibration is on." : null}
        rigs={view.rigs.map((rig) => ({ name: rig.name, status: rig.status, health: rig.health }))}
        chat={chat.map((message) => ({ id: message.id, name: message.display_name || "Member", body: message.deleted ? "Removed" : message.body }))}
        stack={party?.stack}
      />
    </main>
  );
}

function RejectedPanel({ rows }: { rows: RejectionNotice[] }) {
  const groups = rejectionsByMember(rows);
  const last = lastRejectLine(rows);
  if (!groups.length) return null;
  return (
    <section className="sb-rejected-panel" data-testid="rejected-frames">
      <h2>Rejected frames</h2>
      {last ? <p data-testid="last-reject-reason">{last}</p> : null}
      {groups.map((group) => (
        <div key={group.name} data-testid={`rejected-member-${group.name}`}>
          <strong>{group.name}</strong>
          <ul>{group.items.map((item, index) => <li key={`${item.file || "frame"}-${index}`}>{item.file ? `${item.file}: ` : ""}{rejectionLabel(item)}</li>)}</ul>
        </div>
      ))}
    </section>
  );
}

function ChatPanel({ messages, draft, setDraft, send, onFocus }: { messages: ChatMessage[]; draft: string; setDraft(value: string): void; send(event: FormEvent): void; onFocus?: () => void }) {
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    const node = list.current;
    const last = node?.lastElementChild as HTMLElement | null;
    scrollChatList(node, last);
  }, [messages]);
  return (
    <aside className="sb-live-chat" data-testid="live-chat">
      <h2>Chat</h2>
      <ul ref={list}>{messages.map((message) => {
        const body = message.deleted ? "Removed" : visibleChatBody(message.body);
        return <li key={message.id} data-testid={body.startsWith("Framing lock") ? "framing-lock-chat" : undefined}><strong>{message.display_name || "Member"}</strong> {body}</li>;
      })}</ul>
      <form onSubmit={send}>
        <label htmlFor="sb-chat">Message</label>
        <input id="sb-chat" value={draft} onChange={(event) => setDraft(event.target.value)} onFocus={onFocus} />
        <button className="sb-button sb-primary" type="submit" data-testid="live-chat-send">Send</button>
      </form>
    </aside>
  );
}

function unique(values: string[]) {
  return [...new Set(values.filter(Boolean))];
}

function overlayLegendLabel(frame: SkyFrame): string {
  const name = frame.name || frame.member;
  return frame.source === "fov" ? `${name} · FOV` : `${name} · frame`;
}

function fieldSize(frames: SkyFrame[]): { w: number; h: number } | null {
  const sized = frames.filter((frame) => frame.width_deg && frame.height_deg);
  if (!sized.length) return null;
  const host = sized[0];
  return { w: host.width_deg || 1, h: host.height_deg || 1 };
}
