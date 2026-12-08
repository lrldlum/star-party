// App-wide ASIAIR controller: discovery, listing, download, live mode and the
// upload queue, exposed to screens through useAsiair().

import { useSyncExternalStore } from "react";
import { AppState, type AppStateStatus } from "react-native";
import { api, FETCH_CREDENTIALS, getAsiairDrive, getAsiairFolder, getAsiairSeen, getLocalFramePaths, setLocalFramePaths, getPairedAsiair, getServer, getToken, setAsiairDrive, setAsiairFolder, setAsiairSeen, setPairedAsiair, setServer } from "../../api";
import { probeServer, recoverServer } from "../../serverConfig";
import type { AsiairConnection } from "../connection";
import { discoverAsiair, DiscoveryStep, isAsiairSsid, asiairNetworkProblem } from "../discovery";
import { AsiairStorage, sendToAsiair, SendError, SendItem, SendProgress, SentFile } from "../sendToAsiair";
import { browseFolder, groupSubs, lightSources, LightSource, listCalibration, listLights, readHeaders, RemoteSub, SubGroup } from "../listing";
import { DRIVE_LABEL, DriveId, emptyPaths, FramePath, FramePaths, FrameSlot, keepCalibration, listPlan, normFolder, parseFramePaths, shareForDrive, withSlot } from "../framePaths";
import { jobProgress, JobProgress, uploadOrder, UploadJob } from "../job";
import { diag } from "../../diag";
import { calibrationPlan } from "../wizard";
import { copyCalibrationYielding, runAdaptive, shouldInterleave } from "../pipeline";
import { reducedFits, retryingReader } from "../quickPreview";
import { newSubs, startWatch, WatchState } from "../watch";
import { LiveWatcher } from "../live";
import { AsiairSync, Outcome, subKey, verifyLocalCopy } from "../sync";
import { frameTypeOfPath, tagFlatDarks } from "../names";
import { applySession, frameKey, framesAfterStart, probeShareNames, whenCaptured } from "../sessionPick";

/** Paths of Bias_/Dark_ frames on this ASIAIR that are flat darks (tagFlatDarks at the last listing). */
let flatDarkPaths: Set<string> = new Set();
import { FITS_BLOCK, parseFitsHeader } from "../fits";
import { frameRankOf, httpSender, parseRetryAfter, UploadItem, UploadQueue } from "../uploadQueue";
import { LightStream, resumableSend, StreamHttp, StreamRegistry, withStreamResume } from "../streamUpload";
import { browseSmb, onInternetBack, wifiInfo, WifiInfo } from "./network";
import { asiairRoot, ExpoQueueStore, ExpoSyncStore, expoSink, filePartFor, jobStore, nativeUpload, watchStore } from "./storage";
import { directSmbUnavailable, rnConnector } from "./transport";

export type AsiairState = {
  phase: "idle" | "discovering" | "connected" | "error";
  wifi: WifiInfo | null;
  steps: DiscoveryStep[];
  host: string | null;
  via: string | null;
  shares: string[];
  error: string | null;
  listing: boolean;
  groups: SubGroup[];
  listedAt: number | null;
  transfer: { active: boolean; current: string | null; bytes: number; total: number; fileIndex: number; fileCount: number; mbps?: number | null; results: { name: string; outcome: Outcome; detail?: string }[] };
  live: { on: boolean; share: string | null; target: string | null; intervalSec: number; ticks: number; lastTickAt: number | null; lastError: string | null };
  queue: { queued: number; uploading: number; done: number; failed: number; recent: UploadItem[] };
  partyId: string | null;
  stackId: string | null;
  stackName: string | null;
  pairedHost: string | null;
  drive: string | null;
  folder: string | null;
  folderChoice: string[] | null;
  targetName: string | null;
  partyStartMs: number | null;
  /** Set when the party start time is missing. Frames are still listed. */
  timeNotice: string | null;
  send: { active: boolean; progress: SendProgress | null; sent: SentFile[]; error: string | null; errorKind: string | null };
  /** Light folders found (share + Autorun/Plan root) and calibration frames, for the wizard. */
  sources: LightSource[];
  calibration: { flat: RemoteSub[]; dark: RemoteSub[]; bias: RemoteSub[]; darkflat: RemoteSub[] };
  /** The background upload the wizard started. Screens only read this; nothing waits on it. */
  job: UploadJob | null;
  progress: JobProgress | null;
  appState: AppStateStatus;
  /** Live folder watch started by Join party: new light subs after go-live are copied and uploaded. */
  watch: (WatchState & { partyId: string; stackId: string }) | null;
  /** The file being sent to the server right now: bytes up so far and MB/s. */
  upload: { name: string; frameType: string; sent: number; total: number; mbps: number | null; startedAt: number } | null;
  /** ASIAIR drive + folder per frame type (asiair/framePaths). null slot = ASIAIR default folders. */
  framePaths: FramePaths;
  framePathsLoaded: boolean;
  /** Not yet saved to the server (changed on the ASIAIR hotspot); retried on the next load. */
  framePathsDirty: boolean;
  /** Chosen frame types whose drive is not on the ASIAIR right now (USB unplugged). */
  missingPaths: FrameSlot[];
};

const initial: AsiairState = {
  phase: "idle", wifi: null, steps: [], host: null, via: null, shares: [], error: null,
  listing: false, groups: [], listedAt: null,
  transfer: { active: false, current: null, bytes: 0, total: 0, fileIndex: 0, fileCount: 0, results: [] },
  live: { on: false, share: null, target: null, intervalSec: 10, ticks: 0, lastTickAt: null, lastError: null },
  queue: { queued: 0, uploading: 0, done: 0, failed: 0, recent: [] },
  partyId: null, stackId: null, stackName: null,
  pairedHost: null,
  drive: null,
  folder: null,
  folderChoice: null,
  targetName: null,
  partyStartMs: null,
  timeNotice: null,
  send: { active: false, progress: null, sent: [], error: null, errorKind: null },
  sources: [],
  calibration: { flat: [], dark: [], bias: [], darkflat: [] },
  job: null,
  progress: null,
  appState: "active",
  watch: null,
  upload: null,
  framePaths: emptyPaths(),
  framePathsLoaded: false,
  framePathsDirty: false,
  missingPaths: [],
};

let state = initial;
const listeners = new Set<() => void>();
function set(patch: Partial<AsiairState>) {
  state = { ...state, ...patch };
  if ("job" in patch || "queue" in patch) {
    const progress = jobProgress(state.job, queue?.items ?? []);
    let job = state.job;
    if (job && progress?.done && job.phase === "uploading") job = { ...job, phase: "done" };
    state = { ...state, job, progress };
  }
  if ("watch" in patch) {
    try { watchStore.save(state.watch); } catch { /* storage full: the in-memory watch keeps going */ }
  }
  if ("job" in patch) {
    try { jobStore.save(state.job ? { job: state.job, subs: jobSubs } : null); } catch { /* the in-memory job keeps going */ }
  }
  listeners.forEach((l) => l());
}

let pulledKeys: Set<string> | null = null;
async function seenKeys(): Promise<Set<string>> {
  if (!pulledKeys) pulledKeys = new Set(await getAsiairSeen().catch(() => []));
  return pulledKeys;
}
async function remember(frames: { name: string; size: number; mtime?: number; capturedAt?: number; dateObs?: string | null; meta?: { dateObs?: string | null } }[]) {
  const seen = await seenKeys();
  for (const frame of frames) seen.add(frameKey(frame));
  await setAsiairSeen([...seen]).catch(() => {});
}

let conn: AsiairConnection | null = null;
let sync: AsiairSync | null = null;
let live: LiveWatcher | null = null;
let abort = { aborted: false };
let queue: UploadQueue | null = null;
let stopNet: (() => void) | null = null;

function queueSummary(items: UploadItem[]) {
  const c = { queued: 0, uploading: 0, done: 0, failed: 0 };
  for (const i of items) c[i.state]++;
  return { ...c, recent: items.slice(-40).reverse() };
}

async function getQueue(): Promise<UploadQueue> {
  if (queue) return queue;
  const plainSender = httpSender({
    baseUrl: getServer,
    headers: async () => {
      const t = await getToken();
      return t ? { Authorization: `Bearer ${t}` } : ({} as Record<string, string>);
    },
    // Native: FormData streams the file from disk by URI. Web QA build: a Blob from memory.
    filePart: (item) => filePartFor(item),
    nativeUpload, // only if RN XMLHttpRequest is missing; a {uri} part never goes through fetch
    onProgress: (item, sent, total) => {
      const u = state.upload;
      const startedAt = u && u.name === item.filename ? u.startedAt : Date.now();
      const mbps = rate(sent, Date.now() - startedAt);
      if (sent - lastUpMark >= 5 * 1024 * 1024) { lastUpMark = sent; diag("upload_progress", { jobId: item.jobId, file: item.filename, bytes: sent, total, mbps }); }
      set({ upload: { name: item.filename, frameType: item.frameType ?? "light", sent, total, mbps, startedAt } });
    },
  });
  // Calibration frames go over the resumable protocol from the phone's copy: a light found by the watch can stop one
  // mid-way (preemptCalibration) and it continues from the server's offset afterwards (QA e8cd59c P2-C).
  const showProgress = (item: UploadItem, sent: number, total: number) => {
    const u = state.upload;
    const startedAt = u && u.name === item.filename ? u.startedAt : Date.now();
    set({ upload: { name: item.filename, frameType: item.frameType ?? "light", sent, total, mbps: rate(sent, Date.now() - startedAt), startedAt } });
  };
  // QA 44e5528 bug 4: a light whose stream broke continues from the server's offset (not a whole multipart re-send).
  const lightSender = withStreamResume<UploadItem & { rig: string }>(plainSender as any, streamHttp,
    expoSink.readRange ? (p, o, n) => expoSink.readRange!(p, o, n) : undefined, {
      onProgress: showProgress,
      onResumed: (item, at) => diag("upload_resumed", { jobId: item.jobId, file: item.filename, bytes: at, total: item.bytes, via: "stream_resume" }),
      onGone: (item, status) => diag("stream_resume_gone", { jobId: item.jobId, file: item.filename, status }),
    });
  const sender: typeof plainSender = async (item, signal) => {
    if ((item.frameType ?? "light") === "light" || !item.bytes || !expoSink.readRange) return lightSender(item as any, signal);
    const r = await resumableSend(streamHttp, (p, o, n) => expoSink.readRange!(p, o, n), item as any, signal, (sent, total) => showProgress(item, sent, total));
    if (r.resumedAt) diag("upload_resumed", { jobId: item.jobId, file: item.filename, bytes: r.resumedAt, total: item.bytes });
    return r;
  };
  queue = new UploadQueue(new ExpoQueueStore(), sender, {
    join: async (stackId) => { await api(`/api/stacks/${stackId}/join`, { method: "POST" }); },
    onChange: (items) => set({ queue: queueSummary(items) }),
    onSendStart: (item) => {
      lastUpMark = 0;
      set({ upload: { name: item.filename, frameType: item.frameType ?? "light", sent: 0, total: item.bytes ?? 0, mbps: null, startedAt: Date.now() } });
      diag("upload_start", { jobId: item.jobId, file: item.filename, total: item.bytes, frameType: item.frameType ?? "light", attempt: item.attempts });
    },
    online: async () => (await wifiInfo().catch(() => null))?.internet ?? null,
    // QA 263bb4b P2-3: after a server failure, GET /api/health (a few hundred bytes) before any file goes again.
    // QA 44e5528 bug 1: a 429/503 answer's Retry-After comes back with it and sets the next probe's time.
    probe: async () => probeServer(await getServer(), fetch as any, 10000),
    onProbe: (ok, ms, retryAfterMs) => diag("queue_probe", { ok, ms, retryAfterMs }),
    onUploadError: (item, e) => {
      diag("upload_error", { jobId: item.jobId, file: item.filename, frameType: item.frameType ?? "light",
        attempt: item.attempts, kind: e.kind, retry: e.retry, error: e.raw.slice(0, 300) });
      // The phone is online but the server is not answering: maybe the tunnel moved; ask the stable config.
      if (e.kind === "server_unreachable" || e.kind === "network" || e.kind === "tls") {
        // No HTTP answer at all (thrown: TLS, refused, DNS) = the tunnel is gone, like a 530: follow the config now.
        const reason = /^HTTP 530/.test(e.raw) ? "dead_tunnel" as const : /^HTTP \d/.test(e.raw) ? "unreachable" as const : "no_response" as const;
        void getServer().then((s) => recoverServer(s, setServer, { checkCurrent: true, reason, onEvent: (st, f) => diag(st, f) }))
          .then((next) => { if (next) queue?.wake({ serverChanged: true }); }).catch(() => {});
      }
    },
    verify: (item) => verifyLocalCopy(expoSink, item.localPath, item.bytes, item.filename),
    // Lights first: calibration waits while a light is being read or streamed, and while the job copies lights.
    holdCalibration: () => !interleaving && (jobPhase === "lights" || [...streams.values()].some((s) => !s.stream.broken)),
    holdUploads: () => activeStreams() >= MAX_STREAMS,
    calibrationBesideStream: () => interleaving,
    onCancelStream: (item) => { streams.get(item.sourceKey)?.stream.abort("cancelled"); streams.delete(item.sourceKey); },
    onVerifyFail: async (item, reason) => {
      diag("error", { jobId: item.jobId, file: item.filename, where: "verify", error: reason });
      await expoSink.remove(item.localPath).catch(() => {});
      const e = sync?.store.get(item.sourceKey);
      if (e) sync!.store.set({ ...e, state: "seen", bytes: 0, localPath: undefined });
      await sync?.store.flush();
      const n = (recopies.get(item.sourceKey) ?? 0) + 1;
      recopies.set(item.sourceKey, n);
      const job = state.job;
      if (job && item.jobId === job.id) {
        set({ error: reason, job: { ...job, copied: job.copied.filter((k) => k !== item.sourceKey),
          copyFailed: [...job.copyFailed.filter((f) => f.key !== item.sourceKey), { key: item.sourceKey, detail: reason }] } });
        if (n <= 3) void (running ?? Promise.resolve()).catch(() => {}).then(() => runJob()); // re-copy after the current pass
      } else set({ error: reason });
    },
    onSendEnd: (item, r) => {
      const mbps = item.bytes ? rate(item.bytes, r.ms) : null;
      set({ upload: null });
      if (r.error || !r.status || r.status >= 300) {
        diag("error", { jobId: item.jobId, file: item.filename, where: "upload", status: r.status, error: r.error ?? String(r.body?.detail ?? `HTTP ${r.status}`).slice(0, 300) });
      }
      diag("upload_end", { jobId: item.jobId, file: item.filename, bytes: item.bytes, ms: r.ms, mbps, status: r.status, error: r.error });
      if (r.status && r.status < 300 && r.body?.sub) {
        diag("sub_accepted", { jobId: item.jobId, file: item.filename, frameType: item.frameType ?? "light", subStatus: r.body.sub.status, version: r.body.version });
      }
    },
  });
  await queue.init();
  set({ queue: queueSummary(queue.items) });
  stopNet ??= onInternetBack(() => { queue?.wake(); });
  return queue;
}

// ---- upload while reading (streamUpload.ts): one stream per light being read off the ASIAIR
const streams = new StreamRegistry<{ stream: LightStream; jobId?: string; at: number }>();
// QA e8cd59c P2-A: one light streams at a time (the rest are read to the phone and sent whole, one by one, after it);
// with the queue holding while it streams, at most 2 uploads ever share the uplink.
const MAX_STREAMS = 1;
const activeStreams = () => [...streams.values()].filter((s) => s.stream.active).length;
const streamHttp: StreamHttp = async (method, path, init) => {
  const server = await getServer();
  const t = await getToken();
  const headers: Record<string, string> = { ...(t ? { Authorization: `Bearer ${t}` } : {}), ...(init.headers ?? {}) };
  let body: any = init.body;
  if (init.json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(init.json); }
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), init.timeoutMs ?? 60000);
  init.signal?.addEventListener?.("abort", () => ctrl.abort());
  try {
    const r = await fetch(server.replace(/\/$/, "") + path, { ...FETCH_CREDENTIALS, method, headers, body, signal: ctrl.signal });
    const text = await r.text();
    let parsed: any = {};
    try { parsed = text ? JSON.parse(text) : {}; } catch { /* not JSON */ }
    // QA 44e5528 bug 2: the stream's resume path needs the server's Retry-After (429/503).
    return { status: r.status, body: parsed, retryAfterMs: parseRetryAfter(r.headers?.get?.("Retry-After")) };
  } finally {
    clearTimeout(timer);
  }
};
// QA ec77050 P2-1: before the first full light of a new job, send a reduced first look (every 8th Bayer block, about
// 1/8 of the file read, ~0.8 MB sent for a 2600MC frame) so a slow ASIAIR link shows something in seconds instead of
// minutes. Best effort, capped at 90 s (a dropped session is reopened and only the failed rows re-read); the server shows it only until the first real Live view.
const quickSent = new Set<string>();
async function sendQuickPreview(sub: { share: string; path: string; name: string } | undefined, stackId: string,
                                o: { late?: boolean; capMs?: number } = {}) {
  const key = o.late && sub ? `late|${stackId}|${sub.share}/${sub.path}` : stackId;
  if (!sub || !conn || quickSent.has(key)) return;
  quickSent.add(key);
  const t0 = Date.now();
  let stop = false;
  const timer = setTimeout(() => { stop = true; }, o.capMs ?? 90000);
  // QA 44e5528 bug 3: after a drop, wait for the connection to come back (smb() reconnects) before re-opening the file;
  // reads resume at the failed offset. Read-only.
  const rr = retryingReader(async () => (await conn!.tree(sub.share)).openRead(sub.path), () => stop || abort.aborted || !conn, 6, 1000,
    { reconnect: async () => { await conn?.smb(); } });
  try {
    let bytes: Uint8Array | null;
    try {
      bytes = await reducedFits(rr.read, { stopped: () => stop || abort.aborted });
    } finally {
      await rr.close();
    }
    if (!bytes) return;
    const q = o.late ? `?late=1&filename=${encodeURIComponent(sub.name)}` : "";
    const r = await streamHttp("POST", `/api/stacks/${stackId}/quick_preview${q}`, { body: bytes, headers: { "Content-Type": "application/fits" }, timeoutMs: 30000 });
    diag("quick_preview", { stackId, file: sub.name, late: !!o.late, bytes: bytes.length, ms: Date.now() - t0, retries: rr.retries(), opens: rr.opens(), status: r.status,
      used: r.body?.used ?? null, version: r.body?.late_quick_look?.version ?? r.body?.quick_preview?.version ?? null });
  } catch (e) {
    diag("quick_preview", { stackId, file: sub.name, late: !!o.late, ms: Date.now() - t0, retries: rr.retries(), opens: rr.opens(), error: (e as Error).message });
  } finally {
    clearTimeout(timer);
  }
}
// QA e8cd59c P1-A: a light whose READ has ended keeps its stream in `streams` until finish() settles, so Cancel and
// Replace still reach it (it used to be detached and kept uploading at full speed after Cancel).
function stopStreams(why: string, jobId?: string) {
  streams.abortAll(why, jobId);
}

/** Tell the server a copy job is gone: its streams/uploads get 409 from now on (the backstop if a request is in
 * flight). Best effort, a few tries. */
async function cancelJobOnServer(stackId: string | null | undefined, jobId: string, reason: string) {
  if (!stackId) return;
  for (let i = 0; i < 4; i++) {
    try {
      const r = await streamHttp("POST", `/api/stacks/${stackId}/jobs/${encodeURIComponent(jobId)}/cancel`, { json: { reason }, timeoutMs: 15000 });
      diag("job_cancel_server", { jobId, status: r.status, dropped: r.body?.streams_dropped ?? null });
      if (r.status < 500) return;
    } catch (e) {
      diag("job_cancel_server", { jobId, error: (e as Error).message });
    }
    await new Promise((ok) => setTimeout(ok, 2000 * (i + 1)));
  }
}

/** The first header of a light (FITS cards as text, a few KB), read-only. */
async function readHeaderText(sub: RemoteSub): Promise<string | null> {
  if (!conn) return null;
  try {
    return await conn.withTree(sub.share, async (tree) => {
      const f = await tree.openRead(sub.path);
      try {
        let buf = new Uint8Array(0);
        for (let b = 0; b < 8; b++) {
          const chunk = await f.read(b * FITS_BLOCK, FITS_BLOCK);
          if (!chunk.length) return null;
          const next = new Uint8Array(buf.length + chunk.length);
          next.set(buf);
          next.set(chunk, buf.length);
          buf = next;
          const h = parseFitsHeader(buf);
          if (h.complete) {
            let text = "";
            for (let i = 0; i < h.headerBytes; i += 2880) text += String.fromCharCode(...buf.subarray(i, Math.min(h.headerBytes, i + 2880)));
            return text;
          }
        }
        return null;
      } finally {
        await f.close().catch(() => {});
      }
    });
  } catch {
    return null;
  }
}

/** Ask the server to calibrate with this member's matching saved masters (QA 263bb4b P2-2a). Returns the kinds it took. */
async function reuseSavedMasters(stackId: string, light: RemoteSub, o: { flats: boolean; darks: boolean }): Promise<string[]> {
  const t0 = Date.now();
  const header = await readHeaderText(light);
  if (!header) return [];
  // With flats, a saved master bias that matches the lights also removes their sensor offset when there are no
  // darks (flats + flat darks only): the server prefers it (docs/calibration_offset.md). Flat darks are matched to
  // the flats on the server, not to this light.
  const kinds = [...new Set([...(o.darks ? ["dark", "bias"] : []), ...(o.flats ? ["flat", "bias"] : [])])];
  try {
    const r = await streamHttp("POST", `/api/stacks/${stackId}/calibration/reuse`, { json: { rig: "asiair", header, kinds }, timeoutMs: 20000 });
    const reused: string[] = r.status === 200 && Array.isArray(r.body?.reused) ? r.body.reused.filter((k: string) => kinds.includes(k)) : [];
    diag("calibration_reused", { stackId, file: light.name, reused, from: r.body?.from ?? null, status: r.status, ms: Date.now() - t0 });
    return reused;
  } catch (e) {
    diag("calibration_reused", { stackId, file: light.name, error: (e as Error).message, ms: Date.now() - t0 });
    return [];
  }
}

let readStart: { name: string; at: number; from: number } | null = null;
const recopies = new Map<string, number>(); // re-copies after a failed pre-upload check, per file
let copyJobId: string | null = null;
let lastReadMark = 0;
let lastUpMark = 0;
let jobPhase: "lights" | "calibration" | null = null;
let calYield = false;
/** QA 263bb4b P2-2: this job copies calibration between lights (slow link), see runAdaptive. */
let interleaving = false;
/** MB/s of the last whole file read off the ASIAIR (read_file_mbps), null until one finished. */
let lastReadMbps: number | null = null;
/** Below this the ASIAIR link is "slow": a late light gets a quick look first, calibration is interleaved (P2-1/P2-2). */
export const SLOW_READ_MBPS = 2.0;
const slowLink = () => lastReadMbps !== null && lastReadMbps < SLOW_READ_MBPS;
/** Second SMB connection the live watch lists on while calibration is read on `conn` (QA 263bb4b P2-1). */
let watchConn: AsiairConnection | null = null;
/** QA 263bb4b P2-1: how often the Light folder is re-listed while calibration is being copied. */
const CAL_WATCH_MS = 10000;
let currentCopy: Promise<any> | null = null;
/** MB/s (10^6 bytes) over a span, or null when too short to mean anything. */
function rate(bytes: number, ms: number) {
  return ms > 250 && bytes > 0 ? Math.round((bytes / 1e6 / (ms / 1000)) * 100) / 100 : null;
}

function getSync(): AsiairSync {
  if (!conn) throw new Error("Connect to the ASIAIR first");
  if (!sync) {
    sync = new AsiairSync(conn, new ExpoSyncStore(), expoSink, {
      localRoot: asiairRoot(),
      settleMs: 1500,
      // Stop a copy that belongs to a cancelled or replaced job, as well as an explicit Stop.
      // calYield: the live watch found a new light mid-calibration; the calibration copy in hand stops (its .part is
      // kept and resumed right after the light), see tickWatchOnce and copyCalibrationYielding.
      signal: { get aborted() { return abort.aborted || (copyJobId !== null && copyJobId !== (state.job?.id ?? null)) || (calYield && jobPhase === "calibration"); } } as any,
      // Up to 4 x 1 MB READs in flight; steps down to 256 KB x2 then 64 KB x1 after a timeout, back up after
      // reads succeed again (readTuner.ts). Still read-only.
      window: 4,
      onEvent: (stage, fields) => {
        if (stage === "read_file_mbps" && typeof fields.mbps === "number") lastReadMbps = fields.mbps;
        diag(stage, { jobId: state.job?.id, ...fields });
      },
      onFileStart: (sub, from) => {
        readStart = { name: sub.name, at: Date.now(), from };
        const key = subKey(sub);
        const stackId = state.job?.stackId ?? state.stackId;
        const live = streams.get(key);
        // A resumed read (after a link drop) keeps its stream when it continues exactly where the stream is.
        if (live && (from === 0 || live.stream.broken || live.stream.bytesRead !== from)) { live.stream.abort("read restarted"); streams.delete(key); }
        if (!streams.has(key) && from === 0 && (sub.frameType ?? "light") === "light" && stackId && activeStreams() < MAX_STREAMS) {
          streams.set(key, { jobId: state.job?.id, at: Date.now(), stream: new LightStream(streamHttp, stackId,
            { uploadId: `${key}#${sub.size}`, filename: sub.name, size: sub.size, rig: "asiair", jobId: state.job?.id },
            { onSent: (sent, total) => set({ upload: { name: sub.name, frameType: "light", sent, total, mbps: null, startedAt: readStart?.at ?? Date.now() } }) }) });
          diag("stream_start", { jobId: state.job?.id, file: sub.name, total: sub.size });
          const stopped = interleaving ? 0 : queue?.preemptCalibration() ?? 0; // interleaved: calibration shares the uplink
          if (stopped) diag("calibration_upload_preempted", { jobId: state.job?.id, file: sub.name, stopped });
        }
        lastReadMark = from;
        diag("read_start", { jobId: state.job?.id, file: sub.name, total: sub.size, bytes: from, frameType: sub.frameType ?? "light" });
      },
      onBytes: (sub, offset, bytes) => { streams.get(subKey(sub))?.stream.push(offset, bytes); },
      onProgress: (p) => {
        const mbps = readStart && readStart.name === p.sub.name ? rate(p.bytes - readStart.from, Date.now() - readStart.at) : null;
        if (p.bytes - lastReadMark >= 5 * 1024 * 1024) {
          lastReadMark = p.bytes;
          diag("read_progress", { jobId: state.job?.id, file: p.sub.name, bytes: p.bytes, total: p.total, mbps });
        }
        set({ transfer: { ...state.transfer, active: true, current: p.sub.name, bytes: p.bytes, total: p.total, fileIndex: p.fileIndex, fileCount: p.fileCount, mbps } });
      },
      onFileDone: async (entry, sub) => {
        if (copyJobId !== null && copyJobId !== state.job?.id) return; // a cancelled/replaced job's file: keep it on the phone only
        diag("read_end", { jobId: state.job?.id, file: sub.name, bytes: entry.size, total: entry.size,
          mbps: readStart && readStart.name === sub.name ? rate((entry.size ?? 0) - readStart.from, Date.now() - readStart.at) : null });
        const job = state.job;
        const stackId = job?.stackId ?? state.stackId;
        if (!stackId) return; // copied to the phone; queued once a party stack is chosen
        const q = await getQueue();
        const st = streams.get(entry.key);
        const untrack = () => { if (st && streams.get(entry.key) === st) streams.delete(entry.key); };
        const x = { sourceKey: entry.key, localPath: entry.localPath!, filename: sub.name, stackId, rig: "asiair",
          frameType: sub.frameType ?? "light", jobId: job?.id, bytes: entry.size ?? sub.size } as const;
        if (st && !st.stream.broken) {
          const local = entry.localPath!;
          if (expoSink.readRange) st.stream.setLocal((o, n) => expoSink.readRange!(local, o, n)); // a spilled stream sends the rest from here
          // Most of it is on the server already: send the tail and complete in the background, keep copying.
          const item = await q.enqueueStreaming(x);
          void streams.finishTracked(entry.key).then(async (res) => {
            if (st.stream.cancelled) { diag("stream_end", { jobId: job?.id, file: sub.name, ms: Date.now() - st.at, status: null, broken: st.stream.broken }); await q.streamDone(item.id, null); return; }
            diag("stream_end", { jobId: job?.id, file: sub.name, ms: Date.now() - st.at, status: res?.status ?? null,
              broken: st.stream.broken, subStatus: res?.body?.sub?.status });
            if (res?.body?.sub) diag("sub_accepted", { jobId: job?.id, file: sub.name, frameType: "light", subStatus: res.body.sub.status, version: res.body.version, via: "stream" });
            if (state.upload?.name === sub.name) set({ upload: null });
            await q.streamDone(item.id, res, st.stream.uploadId); // broke: resume from the server's offset (bug 4)
          });
        } else {
          if ((sub.frameType ?? "light") === "light") {
            const stopped = interleaving ? 0 : q.preemptCalibration();
            if (stopped) diag("calibration_upload_preempted", { jobId: job?.id, file: sub.name, stopped });
          }
          untrack();
          if (st) diag("stream_end", { jobId: job?.id, file: sub.name, ms: Date.now() - st.at, status: null, broken: st.stream.broken });
          // A light stream that broke during the read: the server may hold part of it under the stream's id (bug 4).
          await q.enqueue(st && !st.stream.cancelled && st.stream.bytesSent > 0 ? { ...x, resumeUploadId: st.stream.uploadId } : x);
        }
        if (job) {
          set({ job: { ...state.job!, copied: [...new Set([...state.job!.copied, entry.key])] } });
          q.pump(); // upload while the rest is still copying
        }
      },
    });
  }
  return sync;
}

export const asiair = {
  get: () => state,
  subscribe(l: () => void) {
    listeners.add(l);
    return () => { listeners.delete(l); };
  },

  async refreshWifi() {
    const wifi = await wifiInfo().catch(() => null);
    set({ wifi });
    return wifi;
  },

  /** Find the ASIAIR: hotspot gateway, Bonjour, asiair.local, subnet, or a typed address. */
  async discover(manualHost?: string) {
    await this.disconnect();
    set({ phase: "discovering", steps: [], error: null });
    // QA B1: the FastAPI-hosted web app cannot open SMB sockets: say why, instead of a misleading "nothing on port 445".
    const noDirect = directSmbUnavailable();
    if (noDirect) {
      set({ phase: "error", steps: [], error: noDirect });
      return false;
    }
    const wifi = await this.refreshWifi();
    const problem = asiairNetworkProblem(wifi, manualHost || null);
    // No Wi-Fi at all: say so at once. A typed address outside this Wi-Fi's subnet may still be routed (mesh,
    // VLANs): one quick probe of just that address (1.5 s), and the plain message only if it does not answer.
    if (problem && !(manualHost && wifi?.type === "wifi")) {
      diag("error", { where: "asiair_network", error: problem, netType: wifi?.type ?? null });
      set({ phase: "error", steps: [], error: problem });
      return false;
    }
    const { found, steps } = await discoverAsiair({
      connector: rnConnector,
      ssid: wifi?.ssid,
      localIp: wifi?.ipAddress,
      manualHost: manualHost || null,
      manualOnly: !!problem,
      bonjour: browseSmb,
      shareNames: probeShareNames(),
      onStep: (s) => set({ steps: [...state.steps, s] }),
    });
    if (!found && problem) {
      diag("error", { where: "asiair_network", error: problem, netType: wifi?.type ?? null, probed: true });
      set({ phase: "error", steps, error: problem });
      return false;
    }
    if (!found) {
      set({ phase: "error", steps, error: "No ASIAIR answered. Check you are on its Wi-Fi (ASIAIR_…), allow Local Network for Star Party, or type its address." });
      return false;
    }
    conn = found.connection;
    sync = null;
    // The first ASIAIR a member connects to becomes theirs; Send to ASIAIR only ever writes to it.
    let paired = await getPairedAsiair().catch(() => null);
    if (!paired) {
      paired = found.host;
      await setPairedAsiair(paired).catch(() => {});
    }
    set({ phase: "connected", host: found.host, via: found.via, shares: found.shares, pairedHost: paired });
    if (state.job && state.job.phase === "paused") void runJob(); // a job from before a relaunch copies the rest
    await this.list().catch(() => {}); // frames show as soon as the ASIAIR is chosen
    return true;
  },

  /** Local copy first (works on the ASIAIR hotspot), then the server; an unsaved local change is pushed. */
  async loadFramePaths() {
    let local: { paths: FramePaths; dirty: boolean } = { paths: emptyPaths(), dirty: false };
    try {
      const raw = await getLocalFramePaths();
      if (raw) { const j = JSON.parse(raw); local = { paths: parseFramePaths(j?.paths ?? j), dirty: !!j?.dirty }; }
    } catch { /* unreadable: defaults */ }
    set({ framePaths: local.paths, framePathsDirty: local.dirty, framePathsLoaded: true });
    try {
      if (local.dirty) await pushFramePaths(local.paths);
      else {
        const res = await api("/api/me/asiair-paths");
        if (!res || typeof res !== "object" || !("paths" in res)) throw new Error("no paths");
        const server = parseFramePaths(res);
        await saveLocalPaths(server, false);
        set({ framePaths: server, framePathsDirty: false });
      }
    } catch { /* offline or signed out: the local copy stands */ }
    return state.framePaths;
  },

  /** Choose (or with null, reset to the default) the drive + folder for one frame type. Saved locally and on the server. */
  async setFramePath(slot: FrameSlot, value: FramePath | null) {
    if (!state.framePathsLoaded) await this.loadFramePaths();
    const next = withSlot(state.framePaths, slot, value);
    set({ framePaths: next, framePathsDirty: true });
    await saveLocalPaths(next, true);
    if (slot === "light") {
      // The chosen lights folder is the selection: drop the old target-folder pick, follow its drive.
      await setAsiairFolder(null).catch(() => {});
      set({ folder: null, folderChoice: null });
      const share = value ? shareForDrive(value.drive, state.shares) : null;
      if (share) { await setAsiairDrive(share).catch(() => {}); set({ drive: share }); }
    }
    await pushFramePaths(next).catch(() => {});
    if (conn) await this.list().catch(() => {});
  },

  /** Sub-folders of a folder on one drive of the connected ASIAIR, for the folder picker. */
  async browse(drive: DriveId, folder: string) {
    if (!conn) throw new Error("Connect to the ASIAIR to browse its folders.");
    const share = shareForDrive(drive, state.shares);
    if (!share) throw new Error(`No ${DRIVE_LABEL[drive]} on this ASIAIR right now.`);
    return browseFolder(conn, share, normFolder(folder));
  },

  async chooseDrive(name: string) {
    await setAsiairDrive(name).catch(() => {});
    set({ drive: name });
    if (conn) await this.list().catch(() => {});
  },

  async chooseFolder(name: string) {
    await setAsiairFolder(name).catch(() => {});
    set({ folder: name, folderChoice: null });
    if (conn) await this.list().catch(() => {});
  },

  async list(withHeaders = false) {
    if (!conn) throw new Error("Connect to the ASIAIR first");
    set({ listing: true, error: null });
    try {
      const all: RemoteSub[] = [];
      const found: RemoteSub[] = [];
      if (!state.framePathsLoaded) await this.loadFramePaths().catch(() => {});
      // Each frame type from its chosen drive + folder; unset types keep the ASIAIR defaults on every drive.
      const paths = state.framePaths;
      const plan = listPlan(paths, state.shares);
      const chosenCal = new Set<string>();
      const seenCal = new Set<string>();
      for (const step of plan.steps) {
        if (step.kind === "light") {
          all.push(...(await listLights(conn, step.share, step.roots ? { roots: step.roots } : {})));
          continue;
        }
        for (const f of await listCalibration(conn, step.share, step.kinds, 2, step.roots ? { roots: step.roots } : {})) {
          const key = `${f.share}/${f.path}`;
          if (seenCal.has(key)) continue;
          seenCal.add(key);
          if (step.chosen) chosenCal.add(key);
          found.push(f);
        }
      }
      const lightShare = paths.light ? shareForDrive(paths.light.drive, state.shares) : null;
      set({ missingPaths: plan.missing });
      // ASIAIR flat darks are Bias_/Dark_ frames at the flats' exposure: file them as darkflat. A Dark_ that matches
      // the PICKED lights' exposure goes back to the darks in pickCalibration (QA P3-D), not here.
      const tagged = tagFlatDarks(found);
      flatDarkPaths = tagged.flatDarks;
      if (!state.partyId) {
        try {
          const cur = await api("/api/parties/current");
          if (cur?.party?.id) set({ partyId: String(cur.party.id) });
        } catch { /* signed out, or no party tonight */ }
      }
      if (state.partyId && state.partyStartMs == null) {
        try {
          const p = await api(`/api/parties/${state.partyId}`);
          const target = p?.target?.name || null;
          const start = Date.parse(p?.created_at || "");
          set({ targetName: target, partyStartMs: Number.isFinite(start) ? start : null });
        } catch { /* the list still shows; the time filter waits for created_at */ }
      }
      const savedDrive = lightShare ?? (await getAsiairDrive().catch(() => null));
      const savedFolder = lightShare ? null : await getAsiairFolder().catch(() => null);
      const driveGuess = savedDrive && state.shares.includes(savedDrive) ? savedDrive : state.shares[0];
      const headerSubs = (driveGuess ? all.filter((s) => s.share === driveGuess) : all).slice(-40);
      if (headerSubs.length) await readHeaders(conn, headerSubs).catch(() => {});
      const seen = await seenKeys();
      const applied = applySession(all, state.shares, {
        savedDrive, savedFolder: lightShare ? null : state.folder || savedFolder, target: lightShare ? null : state.targetName, partyStart: state.partyStartMs, seen,
      });
      if (applied.drive && applied.drive !== savedDrive) await setAsiairDrive(applied.drive).catch(() => {});
      const lights = applied.subs;
      const onDrive = keepCalibration(tagged.files, applied.drive, chosenCal);
      const calDrive = { flat: [] as RemoteSub[], dark: [] as RemoteSub[], bias: [] as RemoteSub[], darkflat: [] as RemoteSub[] };
      for (const f of onDrive) calDrive[f.frameType as "flat" | "dark" | "bias" | "darkflat"].push(f);
      if (withHeaders) await readHeaders(conn, lights.slice(-50));
      set({
        drive: applied.drive, folder: lightShare ? (paths.light?.folder || "/") : state.folder || savedFolder, folderChoice: applied.folderChoice,
        groups: groupSubs(lights), sources: lightSources(lights), calibration: calDrive, listedAt: Date.now(),
        timeNotice: state.partyStartMs == null
          ? "The party start time is not known, so frames already in the folder are included."
          : null,
      });
    } catch (e) {
      set({ error: (e as Error).message });
    } finally {
      set({ listing: false });
    }
  },

  /** Copy every finished sub in the chosen groups, then push the queue. */
  async download(groupKeys: string[]) {
    const s = getSync();
    abort.aborted = false;
    const subs = state.groups.filter((g) => groupKeys.includes(g.key)).flatMap((g) => g.subs);
    set({ transfer: { ...initial.transfer, active: true, fileCount: subs.length } });
    try {
      const results = await s.syncOnce(subs);
      set({ transfer: { ...state.transfer, active: false, results: results.map((r) => ({ name: r.sub.name, outcome: r.outcome, detail: r.detail })) } });
    } catch (e) {
      set({ transfer: { ...state.transfer, active: false }, error: (e as Error).message });
    }
    (await getQueue()).pump();
  },

  cancel() {
    abort.aborted = true;
  },

  /**
   * Cancel the wizard upload: stop the ASIAIR copy, abort the upload in flight (the server keeps nothing of a
   * half-sent file) and drop every queued file of this job. Files already on the server stay there.
   * A cancelled job never comes back (also not after a relaunch).
   */
  async cancelJob() {
    const job = state.job;
    if (!job) return;
    diag("job_cancel", { jobId: job.id });
    const q = await getQueue();
    jobSubs = [];
    set({ job: null, upload: null, transfer: { ...initial.transfer } }); // the copy loop sees the job is gone and stops
    const dropped = await q.cancelJob(job.id); // first: a stream that ends now finds no queue item to re-send
    stopStreams("cancelled");
    void cancelJobOnServer(job.stackId, job.id, "cancelled");
    diag("job_cancelled", { jobId: job.id, dropped });
    set({ queue: queueSummary(q.items) });
  },

  async startLive(share: string, target: string, intervalSec = 10) {
    if (!conn) throw new Error("Connect to the ASIAIR first");
    await this.stopLive();
    abort.aborted = false;
    const q = await getQueue();
    live = new LiveWatcher({
      conn, sync: getSync(), queue: q, share, target, intervalMs: intervalSec * 1000,
      onTick: (t) => {
        const fresh = t.results.filter((r) => r.outcome !== "already").map((r) => ({ name: r.sub.name, outcome: r.outcome, detail: r.detail }));
        set({
          live: { ...state.live, ticks: state.live.ticks + 1, lastTickAt: t.at, lastError: t.error ?? null },
          transfer: { ...state.transfer, active: false, results: [...fresh, ...state.transfer.results].slice(0, 100) },
        });
      },
    });
    set({ live: { on: true, share, target, intervalSec, ticks: 0, lastTickAt: null, lastError: null } });
    live.start();
  },

  async stopLive() {
    if (live) await live.stop();
    live = null;
    set({ live: { ...state.live, on: false } });
  },

  /** Find (or start) the party's stack on the server and join it. */
  async usePartyStack(partyId: string, partyName?: string, rigId?: number | null) {
    set({ partyId });
    const found = await api(`/api/stacks?party_id=${encodeURIComponent(partyId)}`);
    let stack = found.stacks?.[0];
    if (!stack) stack = await api("/api/stacks", { method: "POST", body: JSON.stringify({ name: partyName || "Star Party stack", party_id: Number(partyId) }) });
    // Join (or re-join) with the chosen Profile rig so every sub and master records which gear shot it.
    if (!stack.joined || rigId) await api(`/api/stacks/${stack.id}/join`, { method: "POST", body: JSON.stringify({ rig_id: rigId ?? null }) });
    set({ stackId: stack.id, stackName: stack.name });
    // Subs already copied before a stack was picked go in now.
    const q = await getQueue();
    for (const e of sync?.store.entries() ?? []) {
      if (e.state !== "done" || !e.localPath) continue;
      // Keep the frame type: a calibration frame queued as a light would go to /subs (and be rejected there).
      const frameType = frameTypeOfPath(e.path, flatDarkPaths);
      if (!frameType) continue;
      await q.enqueue({ sourceKey: e.key, localPath: e.localPath, filename: e.path.split("/").pop()!, stackId: stack.id, rig: "asiair",
        frameType, jobId: state.job && state.job.stackId === stack.id && state.job.files.some((f) => f.key === e.key) ? state.job.id : undefined,
        bytes: e.size });
    }
    q.pump();
    return stack;
  },

  async retryUploads() {
    const q = await getQueue();
    await q.retryFailed();
    return q.wake();
  },

  /** Copy downloaded masters onto this member's own ASIAIR (eMMC or USB/SD) under StarParty/<party>/<target>/. */
  async sendMasters(items: SendItem[], storage: AsiairStorage) {
    set({ send: { active: true, progress: null, sent: [], error: null, errorKind: null } });
    try {
      if (!conn) throw new SendError("disconnected", "Connect to your ASIAIR first (Capture → Connect ASIAIR), on its Wi-Fi.");
      const pairedHost = state.pairedHost ?? (await getPairedAsiair().catch(() => null));
      const sent = await sendToAsiair(items, {
        connection: conn,
        pairedHost,
        storage,
        // Stop a copy that belongs to a cancelled or replaced job, as well as an explicit Stop.
      signal: { get aborted() { return abort.aborted || (copyJobId !== null && copyJobId !== (state.job?.id ?? null)); } } as any,
        onAsiairNetwork: async () => {
          const wifi = await this.refreshWifi();
          if (isAsiairSsid(wifi?.ssid)) return true;
          try {
            await conn!.smb(); // same LAN as the ASIAIR (station mode): it still answers
            return true;
          } catch {
            return false;
          }
        },
        onProgress: (p) => set({ send: { ...state.send, progress: p } }),
      });
      set({ send: { active: false, progress: state.send.progress, sent, error: null, errorKind: null } });
      return sent;
    } catch (e) {
      const err = e instanceof SendError ? e : new SendError("failed", (e as Error).message);
      set({ send: { ...state.send, active: false, error: err.message, errorKind: err.kind } });
      return [];
    }
  },

  /**
   * Wizard's last step: join the party and its stack, then copy + upload in the background.
   * Returns once the job is set up; screens can go back, close or open live view while it runs.
   */
  async startUploadJob(o: { partyId: string; partyName?: string; rigId?: number | null; sourceKeys: string[]; lights: RemoteSub[]; flats: boolean; darks: boolean; watch?: boolean }) {
    if (!conn) throw new Error("Connect to the ASIAIR first");
    await api(`/api/parties/${encodeURIComponent(o.partyId)}/join`, { method: "POST" });
    const stack = await this.usePartyStack(o.partyId, o.partyName, o.rigId ?? null);
    // Exactly the subs ticked in the picker, plus a capped, matching set of the chosen calibration.
    let cal = calibrationPlan(state.calibration, o.lights, { flats: o.flats, darks: o.darks }).files;
    // A Dark_ frame the plan gave back to the darks (it matches these lights) uploads as a dark (QA P3-D).
    for (const f of cal) if (f.frameType === "dark") flatDarkPaths.delete(f.path);
    // QA 263bb4b P2-2a: masters this member already has from an earlier party that match these lights (camera, gain,
    // binning, dark exposure, sensor temperature within 2 C; flats: same night and filter) calibrate from the first
    // light, and those frames are not copied again (0 s of ASIAIR reading).
    const reusedCalibration = (o.flats || o.darks) && o.lights.length ? await reuseSavedMasters(stack.id, o.lights[0], { flats: o.flats, darks: o.darks }) : [];
    if (reusedCalibration.length) cal = cal.filter((f) => !reusedCalibration.includes(f.frameType ?? ""));
    const subs = uploadOrder([...cal, ...o.lights]);
    const job: UploadJob = {
      id: `job-${Date.now().toString(36)}`, partyId: o.partyId, stackId: stack.id, stackName: stack.name ?? null,
      files: subs.map((s) => ({ key: subKey(s), name: s.name, frameType: s.frameType ?? "light" })),
      copied: [], copyFailed: [], phase: "copying", startedAt: Date.now(), pausedReason: null,
      ...(reusedCalibration.length ? { reusedCalibration } : {}),
    };
    jobSubs = subs;
    const old = state.job;
    if (old && old.phase !== "done") {
      // A new upload replaces the old one: its unsent files are dropped, its copy stops.
      diag("job_replace", { jobId: old.id, by: job.id });
      const q = await getQueue();
      await q.cancelJob(old.id);
      stopStreams("replaced");
      void cancelJobOnServer(old.stackId, old.id, "replaced");
    }
    set({ job });
    diag("job_created", { jobId: job.id, partyId: o.partyId, stackId: stack.id, lights: o.lights.length, calibration: cal.length,
      bytes: subs.reduce((n, x) => n + (x.size ?? 0), 0) });
    if (o.watch !== false) {
      // Go live: everything on the card right now is "seen", so only subs saved from here on are swept in.
      const present = state.groups.flatMap((g) => g.subs);
      const start = state.partyStartMs;
      const baseline = start ? present.filter((s) => whenCaptured(s) <= start) : present;
      const sources = o.sourceKeys.length ? o.sourceKeys : state.sources.map((x) => x.key);
      set({ watch: { ...startWatch(baseline, sources), partyId: o.partyId, stackId: stack.id } });
      scheduleWatch(1000);
    }
    void runJob();
    return job;
  },

  pauseWatch() {
    if (state.watch?.status === "watching") set({ watch: { ...state.watch, status: "paused" } });
    if (watchTimer) clearTimeout(watchTimer);
    watchTimer = null;
  },

  resumeWatch() {
    if (!state.watch || state.watch.status === "stopped") return;
    set({ watch: { ...state.watch, status: "watching", lastError: conn ? null : "Reconnect to the ASIAIR to keep watching." } });
    scheduleWatch(0);
  },

  stopWatch() {
    if (state.watch) set({ watch: { ...state.watch, status: "stopped" } });
    if (watchTimer) clearTimeout(watchTimer);
    watchTimer = null;
  },

  /** One check now (also what the timer and coming back to the app call). */
  checkWatchNow() { return tickWatch(); },

  /** Retry what failed: uploads the server refused or dropped, and copies that broke off. */
  async retryJob() {
    const q = await getQueue();
    await q.retryFailed();
    if (state.job && state.job.copyFailed.length) set({ job: { ...state.job, copyFailed: [], phase: "copying" } });
    if (state.job && state.job.phase !== "copying") set({ job: { ...state.job, phase: "uploading" } });
    void runJob();
  },

  dismissJob() {
    if (state.job && state.progress?.done && state.watch?.status !== "watching") { jobSubs = []; set({ job: null }); }
  },

  async forgetPairedAsiair() {
    await setPairedAsiair(null);
    set({ pairedHost: null });
  },

  async disconnect() {
    await this.stopLive();
    if (conn) await conn.close().catch(() => {});
    if (watchConn) await watchConn.close().catch(() => {});
    watchConn = null;
    conn = null;
    sync = null;
    set({ phase: "idle", host: null, via: null, shares: [], groups: [], sources: [], calibration: { flat: [], dark: [], bias: [], darkflat: [] } });
  },
};

let jobSubs: RemoteSub[] = [];
let watchTimer: any = null;
let watchBusy: Promise<void> | null = null;

function scheduleWatch(ms: number) {
  if (watchTimer) clearTimeout(watchTimer);
  watchTimer = setTimeout(() => { watchTimer = null; void tickWatch(); }, ms);
}

/**
 * Live folder watch, one pass: list the watched light folders (read-only), copy subs written after go-live that
 * were never seen, queue them for the party's stack, and upload. A sub the ASIAIR is still writing is skipped
 * until it is finished. Never writes, renames, moves or deletes anything on the ASIAIR.
 */
function tickWatch(): Promise<void> {
  if (!watchBusy) watchBusy = tickWatchOnce().finally(() => {
    watchBusy = null;
    // While calibration is being copied, look every 10 s: a new light stops it (QA 263bb4b P2-1, 50 s detection before).
    if (state.watch?.status === "watching" && state.appState === "active") scheduleWatch(running && jobPhase === "calibration" ? Math.min(CAL_WATCH_MS, state.watch.intervalSec * 1000) : state.watch.intervalSec * 1000);
  });
  return watchBusy;
}

async function tickWatchOnce() {
  const w = state.watch;
  if (!w || w.status !== "watching") return;
  if (!conn) { set({ watch: { ...w, lastError: "Reconnect to the ASIAIR to keep watching.", lastCheckAt: Date.now() } }); return; }
  try {
    // One SMB transfer at a time. While the job copies lights, let it finish; while it copies calibration,
    // only wait for the file in hand: the calibration loop yields to this check before its next file, so a
    // light saved mid-calibration goes up next instead of after every flat, dark and bias.
    // Never `await running` here: the calibration loop itself waits for this tick (watchBusy), so waiting on the
    // whole run deadlocked the job right after the lights (calibration never started). Wait only while the job
    // is NOT in its calibration phase (lights copying/draining, setup), then for the one calibration file in hand.
    while (running && jobPhase !== "calibration") await new Promise((r) => setTimeout(r, 500));
    // List first (a few small requests): only when a new light is there does the calibration copy in hand stop
    // (calYield; its .part is kept and resumes right after this light), instead of the light waiting for it.
    const shares = [...new Set((w.sources.length ? w.sources.map((k) => k.split("|")[0]) : state.shares))];
    const roots = [...new Set(w.sources.map((k) => k.split("|")[1]).filter(Boolean))];
    // QA 263bb4b P2-1: while calibration is read on `conn`, list on a second connection: on the same one the listing
    // queued behind up to 4 MB of READ answers (and every stall), so a new light was noticed ~50 s late.
    const calCopying = !!(running && jobPhase === "calibration" && currentCopy);
    const listOn = async (c: AsiairConnection) => {
      const out: RemoteSub[] = [];
      for (const share of shares) out.push(...(await listLights(c, share, roots.length ? { roots } : {})));
      return out;
    };
    const tl = Date.now();
    let listed: RemoteSub[];
    if (calCopying) {
      try {
        watchConn ??= conn.sibling();
        listed = await listOn(watchConn);
      } catch (e) {
        diag("watch_list_sibling_failed", { error: (e as Error).message });
        watchConn?.drop();
        watchConn = null;
        listed = await listOn(conn);
      }
    } else listed = await listOn(conn);
    const partyStart = state.partyStartMs;
    let fresh: RemoteSub[];
    if (partyStart) {
      const seen = await seenKeys();
      fresh = framesAfterStart(listed, partyStart, seen);
    } else fresh = newSubs(listed, state.watch!);
    if (fresh.length && running && jobPhase === "calibration" && currentCopy) {
      calYield = true;
      diag("watch_preempt_calibration", { jobId: state.job?.id, lights: fresh.length, listMs: Date.now() - tl, sibling: calCopying });
      // Stop the calibration read at once: drop its connection, so the READ answers already queued on it (up to 4 MB,
      // 4-8 s at 0.5 MB/s, longer in a stall) are not waited for. Its .part is kept and it resumes after the light.
      conn.drop();
      try { await currentCopy.catch(() => {}); } finally { calYield = false; }
      // Slow link: the light's full read takes ~2 min; first its reduced frame (~1/8 of the bytes), so the Live
      // view moves within about half a minute (provisional; the full light replaces it).
      if (slowLink() && w.stackId) for (const f of fresh.slice(0, 1)) await sendQuickPreview(f, w.stackId, { late: true, capMs: 45000 });
    }
    let added: RemoteSub[] = [];
    if (fresh.length) {
      const q = await getQueue();
      const results = await getSync().syncOnce(fresh);
      for (const r of results) {
        if (r.entry?.state !== "done" || !r.entry.localPath) continue; // still being written: next pass
        added.push(r.sub);
        await q.enqueue({ sourceKey: subKey(r.sub), localPath: r.entry.localPath, filename: r.sub.name, stackId: w.stackId, rig: "asiair",
          frameType: "light", jobId: state.job?.id });
      }
      if (added.length && state.job && state.job.stackId === w.stackId) {
        const have = new Set(state.job.files.map((f) => f.key));
        const files = added.filter((x) => !have.has(subKey(x))).map((x) => ({ key: subKey(x), name: x.name, frameType: "light" as const }));
        set({ job: { ...state.job, files: [...state.job.files, ...files], copied: [...new Set([...state.job.copied, ...added.map(subKey)])], phase: "uploading" } });
      }
      void q.pump();
      if (added.length) await remember(added);
    }
    const cur = state.watch!;
    set({ watch: { ...cur, seen: [...new Set([...cur.seen, ...added.map(subKey)])], found: cur.found + added.length, lastCheckAt: Date.now(), lastError: null } });
  } catch (e) {
    set({ watch: { ...state.watch!, lastCheckAt: Date.now(), lastError: (e as Error).message } });
  }
}

// A watch from before a restart comes back paused (the ASIAIR connection is gone); its seen-set is kept.
try {
  const saved = watchStore.load();
  if (saved && saved.goLiveAt && saved.status !== "stopped") state = { ...state, watch: { ...saved, status: "paused", lastError: "Reconnect to the ASIAIR, then Resume." } };
} catch { /* no saved watch */ }

// The upload job and queue from before a relaunch come back: the banner shows again and queued files upload
// right away (copying the rest off the ASIAIR resumes once it is reconnected). Cancelled jobs were cleared.
try {
  const saved = jobStore.load();
  if (saved?.job?.id) {
    jobSubs = Array.isArray(saved.subs) ? saved.subs : [];
    const needsCopy = jobSubs.some((x: RemoteSub) => !saved.job.copied?.includes(subKey(x)));
    state = { ...state, job: { ...saved.job, phase: saved.job.phase === "done" ? "done" : needsCopy ? "paused" : "uploading",
      pausedReason: needsCopy ? "Reconnect to the ASIAIR to copy the rest." : null } };
  }
} catch { /* no saved job */ }
setTimeout(() => {
  getQueue().then((q) => { set({ job: state.job, queue: queueSummary(q.items) }); return q.pump(); }).catch(() => {});
}, 0);
let running: Promise<void> | null = null;

/** Copy the job's remaining files off the ASIAIR (resumable), queue each as it lands, then drain the queue. */
let runningJobId: string | null = null;
function runJob(): Promise<void> {
  const id = state.job?.id ?? null;
  if (running && runningJobId === id) return running;
  // A different (new) job: let the old run notice it was replaced and stop, then run this one.
  const prev = running ?? Promise.resolve();
  runningJobId = id;
  const mine: Promise<void> = prev.catch(() => {}).then(() => runJobOnce()).finally(() => { if (running === mine) { running = null; runningJobId = null; } });
  running = mine;
  return mine;
}

async function runJobOnce() {
  const job = state.job;
  if (!job) return;
  const q = await getQueue();
  const mine = () => state.job?.id === job.id; // false once cancelled or replaced: stop touching state.job
  const left = () => (mine() ? jobSubs.filter((s) => !state.job!.copied.includes(subKey(s))) : []);
  if (left().length && !conn) {
    set({ job: { ...state.job!, phase: "paused", pausedReason: "ASIAIR disconnected. Reconnect to copy the rest." } });
    await q.pump();
    set({ queue: queueSummary(q.items) });
    return;
  }
  // Lights first (pipelined read + upload), then calibration in the background: see pipeline.ts.
  interleaving = false;
  const ok = await runAdaptive(left(), {
    decide: (rest) => {
      const lightBytesLeft = rest.lights.reduce((n, x) => n + (x.size ?? 0), 0);
      const yes = shouldInterleave({ readMbps: lastReadMbps, lightBytesLeft, calFiles: rest.cal.length, slowMbps: SLOW_READ_MBPS });
      diag("calibration_plan", { jobId: job.id, mode: yes ? "interleave" : "lights_first", readMbps: lastReadMbps, lights: rest.lights.length,
        calibration: rest.cal.length, lightsFirstSeconds: lastReadMbps ? Math.round(lightBytesLeft / (lastReadMbps * 1e6)) : null });
      return yes;
    },
    onInterleave: (plan) => { interleaving = true; diag("calibration_interleave", { jobId: job.id, batches: plan.map((b) => `${b.phase[0]}${b.files.length}`).join(",") }); },
    copy: async (remaining, phase) => {
      if (!mine()) return false;
      if (!conn) {
        set({ job: { ...state.job!, phase: "paused", pausedReason: "ASIAIR disconnected. Reconnect to copy the rest." } });
        return false;
      }
      set({ job: { ...state.job!, phase: "copying", pausedReason: null }, transfer: { ...initial.transfer, active: true, fileCount: remaining.length } });
      diag("phase_start", { jobId: job.id, phase, files: remaining.length });
      abort.aborted = false;
      try {
        jobPhase = phase;
        copyJobId = job.id;
        let results: Awaited<ReturnType<AsiairSync["syncOnce"]>> = [];
        if (phase === "lights") {
          if (!state.job!.copied.length) await sendQuickPreview(remaining.find((x) => (x.frameType ?? "light") === "light"), job.stackId);
          results = await getSync().syncOnce(remaining);
        }
        else {
          results = await copyCalibrationYielding(remaining, {
            copyOne: (f) => getSync().syncOnce([f]),
            beforeEach: async () => { if (watchBusy) await watchBusy.catch(() => {}); }, // a live-watch light goes first
            stopped: () => abort.aborted || !mine(),
            onCopy: (p) => { currentCopy = p; },
          });
        }
        copyJobId = null;
        if (!mine()) return false; // cancelled or replaced while copying
        const copied = new Set(state.job!.copied);
        const failed = state.job!.copyFailed.filter((f) => !remaining.some((s) => subKey(s) === f.key));
        for (const r of results) {
          const key = subKey(r.sub);
          if (r.entry?.state === "done" && r.entry.localPath) {
            if (!copied.has(key)) {
              // "already on the phone" never fires onFileDone: queue it here.
              await q.enqueue({ sourceKey: key, localPath: r.entry.localPath, filename: r.sub.name, stackId: job.stackId, rig: "asiair",
                frameType: r.sub.frameType ?? "light", jobId: job.id, bytes: r.entry.size ?? r.sub.size });
            }
            copied.add(key);
          } else {
            failed.push({ key, detail: r.detail ?? r.outcome });
            diag("error", { jobId: job.id, file: r.sub.name, where: "asiair_read", error: r.detail ?? r.outcome });
          }
        }
        set({
          job: { ...state.job!, copied: [...copied], copyFailed: failed, phase: "uploading" },
          transfer: { ...state.transfer, active: false, results: results.map((r) => ({ name: r.sub.name, outcome: r.outcome, detail: r.detail })) },
        });
        return true;
      } catch (e) {
        currentCopy = null;
        copyJobId = null;
        if (!mine()) return false;
        // Usually the ASIAIR Wi-Fi dropped or iOS suspended the app: resume when the app is active again.
        diag("error", { jobId: job.id, where: "copy", error: (e as Error).message });
        set({ job: { ...state.job!, phase: "paused", pausedReason: (e as Error).message }, transfer: { ...state.transfer, active: false } });
        return false;
      }
    },
    drain: async (phase) => {
      if (phase === "lights") {
        // Every light must be on the server before any calibration is read: if one is backing off (server or
        // tunnel down, offline), keep waiting on the queue's retry timer. A light the server refused for good
        // (4xx, "failed") does not hold the job.
        const lightsLeft = () => q.items.some((x) => x.jobId === job.id && frameRankOf(x) === 0 && (x.state === "queued" || x.state === "uploading"));
        while (mine()) {
          await q.pump();
          if (!lightsLeft()) break;
          await new Promise((r) => setTimeout(r, 1000));
        }
      } else {
        await q.pump();
      }
      set({ queue: queueSummary(q.items) });
      diag("phase_end", { jobId: job.id, phase });
    },
  });
  jobPhase = null;
  interleaving = false;
  if (!ok) return;
  if (state.job && state.job.phase === "copying") set({ job: { ...state.job, phase: "uploading" } });
  await q.pump();
  set({ queue: queueSummary(q.items) });
}

// iOS suspends the app's JavaScript (and its sockets) shortly after it leaves the screen, so a copy or
// upload cannot keep going in the background. When the app comes back: retry queued uploads now and
// resume copying from the bytes already on the phone.
AppState.addEventListener?.("change", (next) => {
  set({ appState: next });
  if (next !== "active") return;
  queue?.wake();
  if (state.watch?.status === "watching") void tickWatch(); // catch up on subs saved while the app was away
  if (state.job && (state.job.phase === "paused" || state.job.phase === "copying" || state.job.phase === "uploading")) void runJob();
});

export function useAsiair(): AsiairState {
  return useSyncExternalStore(asiair.subscribe, asiair.get, asiair.get);
}

async function saveLocalPaths(paths: FramePaths, dirty: boolean) {
  await setLocalFramePaths(JSON.stringify({ paths, dirty })).catch(() => {});
}

/** PUT the full setting; on success the local copy is clean. Throws when offline (the dirty flag stays). */
async function pushFramePaths(paths: FramePaths) {
  const res = await api("/api/me/asiair-paths", { method: "PUT", body: JSON.stringify(paths) });
  if (!res || typeof res !== "object" || !("paths" in res)) throw new Error("The server did not save the folders.");
  const saved = parseFramePaths(res);
  await saveLocalPaths(saved, false);
  set({ framePaths: saved, framePathsDirty: false });
}
