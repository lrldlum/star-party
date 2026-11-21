// App-wide ASIAIR controller: discovery, listing, download, live mode and the
// upload queue, exposed to screens through useAsiair().

import { useSyncExternalStore } from "react";
import { AppState, type AppStateStatus } from "react-native";
import { api, getPairedAsiair, getServer, getToken, setPairedAsiair } from "../../api";
import type { AsiairConnection } from "../connection";
import { discoverAsiair, DiscoveryStep, isAsiairSsid } from "../discovery";
import { AsiairStorage, sendToAsiair, SendError, SendItem, SendProgress, SentFile } from "../sendToAsiair";
import { groupSubs, lightSources, LightSource, listCalibration, listLights, readHeaders, RemoteSub, SubGroup } from "../listing";
import { jobProgress, JobProgress, uploadOrder, UploadJob } from "../job";
import { diag } from "../../diag";
import { pickCalibration } from "../wizard";
import { runLightsFirst } from "../pipeline";
import { newSubs, startWatch, WatchState } from "../watch";
import { LiveWatcher } from "../live";
import { AsiairSync, Outcome, subKey } from "../sync";
import { httpSender, UploadItem, UploadQueue } from "../uploadQueue";
import { browseSmb, onInternetBack, wifiInfo, WifiInfo } from "./network";
import { asiairRoot, ExpoQueueStore, ExpoSyncStore, expoSink, filePartFor, watchStore } from "./storage";
import { rnConnector } from "./transport";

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
  send: { active: boolean; progress: SendProgress | null; sent: SentFile[]; error: string | null; errorKind: string | null };
  /** Light folders found (share + Autorun/Plan root) and calibration frames, for the wizard. */
  sources: LightSource[];
  calibration: { flat: RemoteSub[]; dark: RemoteSub[]; bias: RemoteSub[] };
  /** The background upload the wizard started. Screens only read this; nothing waits on it. */
  job: UploadJob | null;
  progress: JobProgress | null;
  appState: AppStateStatus;
  /** Live folder watch started by Join party: new light subs after go-live are copied and uploaded. */
  watch: (WatchState & { partyId: string; stackId: string }) | null;
  /** The file being sent to the server right now: bytes up so far and MB/s. */
  upload: { name: string; frameType: string; sent: number; total: number; mbps: number | null; startedAt: number } | null;
};

const initial: AsiairState = {
  phase: "idle", wifi: null, steps: [], host: null, via: null, shares: [], error: null,
  listing: false, groups: [], listedAt: null,
  transfer: { active: false, current: null, bytes: 0, total: 0, fileIndex: 0, fileCount: 0, results: [] },
  live: { on: false, share: null, target: null, intervalSec: 10, ticks: 0, lastTickAt: null, lastError: null },
  queue: { queued: 0, uploading: 0, done: 0, failed: 0, recent: [] },
  partyId: null, stackId: null, stackName: null,
  pairedHost: null,
  send: { active: false, progress: null, sent: [], error: null, errorKind: null },
  sources: [],
  calibration: { flat: [], dark: [], bias: [] },
  job: null,
  progress: null,
  appState: "active",
  watch: null,
  upload: null,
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
  listeners.forEach((l) => l());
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
  const sender = httpSender({
    baseUrl: getServer,
    headers: async () => {
      const t = await getToken();
      return t ? { Authorization: `Bearer ${t}` } : ({} as Record<string, string>);
    },
    // Native: FormData streams the file from disk by URI. Web QA build: a Blob from memory.
    filePart: (item) => filePartFor(item),
    onProgress: (item, sent, total) => {
      const u = state.upload;
      const startedAt = u && u.name === item.filename ? u.startedAt : Date.now();
      const mbps = rate(sent, Date.now() - startedAt);
      if (sent - lastUpMark >= 5 * 1024 * 1024) { lastUpMark = sent; diag("upload_progress", { jobId: item.jobId, file: item.filename, bytes: sent, total, mbps }); }
      set({ upload: { name: item.filename, frameType: item.frameType ?? "light", sent, total, mbps, startedAt } });
    },
  });
  queue = new UploadQueue(new ExpoQueueStore(), sender, {
    join: async (stackId) => { await api(`/api/stacks/${stackId}/join`, { method: "POST" }); },
    onChange: (items) => set({ queue: queueSummary(items) }),
    onSendStart: (item) => {
      lastUpMark = 0;
      set({ upload: { name: item.filename, frameType: item.frameType ?? "light", sent: 0, total: item.bytes ?? 0, mbps: null, startedAt: Date.now() } });
      diag("upload_start", { jobId: item.jobId, file: item.filename, total: item.bytes, frameType: item.frameType ?? "light", attempt: item.attempts });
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

let readStart: { name: string; at: number; from: number } | null = null;
let lastReadMark = 0;
let lastUpMark = 0;
let jobPhase: "lights" | "calibration" | null = null;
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
      signal: abort,
      window: 8, // 8 x 1 MB READs in flight (large-MTU ASIAIR); still read-only
      onFileStart: (sub, from) => {
        readStart = { name: sub.name, at: Date.now(), from };
        lastReadMark = from;
        diag("read_start", { jobId: state.job?.id, file: sub.name, total: sub.size, bytes: from, frameType: sub.frameType ?? "light" });
      },
      onProgress: (p) => {
        const mbps = readStart && readStart.name === p.sub.name ? rate(p.bytes - readStart.from, Date.now() - readStart.at) : null;
        if (p.bytes - lastReadMark >= 5 * 1024 * 1024) {
          lastReadMark = p.bytes;
          diag("read_progress", { jobId: state.job?.id, file: p.sub.name, bytes: p.bytes, total: p.total, mbps });
        }
        set({ transfer: { ...state.transfer, active: true, current: p.sub.name, bytes: p.bytes, total: p.total, fileIndex: p.fileIndex, fileCount: p.fileCount, mbps } });
      },
      onFileDone: async (entry, sub) => {
        diag("read_end", { jobId: state.job?.id, file: sub.name, bytes: entry.size, total: entry.size,
          mbps: readStart && readStart.name === sub.name ? rate((entry.size ?? 0) - readStart.from, Date.now() - readStart.at) : null });
        const job = state.job;
        const stackId = job?.stackId ?? state.stackId;
        if (!stackId) return; // copied to the phone; queued once a party stack is chosen
        const q = await getQueue();
        await q.enqueue({ sourceKey: entry.key, localPath: entry.localPath!, filename: sub.name, stackId, rig: "asiair",
          frameType: sub.frameType ?? "light", jobId: job?.id, bytes: entry.size ?? sub.size });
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
    const wifi = await this.refreshWifi();
    const { found, steps } = await discoverAsiair({
      connector: rnConnector,
      ssid: wifi?.ssid,
      localIp: wifi?.ipAddress,
      manualHost: manualHost || null,
      bonjour: browseSmb,
      onStep: (s) => set({ steps: [...state.steps, s] }),
    });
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
    return true;
  },

  async list(withHeaders = false) {
    if (!conn) throw new Error("Connect to the ASIAIR first");
    set({ listing: true, error: null });
    try {
      const all: RemoteSub[] = [];
      const cal = { flat: [] as RemoteSub[], dark: [] as RemoteSub[], bias: [] as RemoteSub[] };
      for (const share of state.shares) {
        all.push(...(await listLights(conn, share)));
        for (const f of await listCalibration(conn, share, ["flat", "dark", "bias"])) cal[f.frameType as "flat" | "dark" | "bias"].push(f);
      }
      if (withHeaders) await readHeaders(conn, all.slice(-50));
      set({ groups: groupSubs(all), sources: lightSources(all), calibration: cal, listedAt: Date.now() });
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
    diag("job_cancel", { jobId: state.job?.id });
    abort.aborted = true;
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
      if (e.state === "done" && e.localPath) await q.enqueue({ sourceKey: e.key, localPath: e.localPath, filename: e.path.split("/").pop()!, stackId: stack.id, rig: "asiair" });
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
        signal: abort,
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
    const capped = pickCalibration(state.calibration, o.lights);
    const cal = [...(o.flats ? capped.flat : []), ...(o.darks ? [...capped.dark, ...capped.bias] : [])];
    const subs = uploadOrder([...cal, ...o.lights]);
    jobSubs = subs;
    const job: UploadJob = {
      id: `job-${Date.now().toString(36)}`, partyId: o.partyId, stackId: stack.id, stackName: stack.name ?? null,
      files: subs.map((s) => ({ key: subKey(s), name: s.name, frameType: s.frameType ?? "light" })),
      copied: [], copyFailed: [], phase: "copying", startedAt: Date.now(), pausedReason: null,
    };
    if (state.job && state.job.phase !== "done") diag("job_replace", { jobId: state.job.id, by: job.id });
    set({ job });
    diag("job_created", { jobId: job.id, partyId: o.partyId, stackId: stack.id, lights: o.lights.length, calibration: cal.length,
      bytes: subs.reduce((n, x) => n + (x.size ?? 0), 0) });
    if (o.watch !== false) {
      // Go live: everything on the card right now is "seen", so only subs saved from here on are swept in.
      const present = state.groups.flatMap((g) => g.subs);
      const sources = o.sourceKeys.length ? o.sourceKeys : state.sources.map((x) => x.key);
      set({ watch: { ...startWatch(present, sources), partyId: o.partyId, stackId: stack.id } });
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
    if (state.job && state.progress?.done && state.watch?.status !== "watching") set({ job: null });
  },

  async forgetPairedAsiair() {
    await setPairedAsiair(null);
    set({ pairedHost: null });
  },

  async disconnect() {
    await this.stopLive();
    if (conn) await conn.close().catch(() => {});
    conn = null;
    sync = null;
    set({ phase: "idle", host: null, via: null, shares: [], groups: [], sources: [], calibration: { flat: [], dark: [], bias: [] } });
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
    if (state.watch?.status === "watching" && state.appState === "active") scheduleWatch(state.watch.intervalSec * 1000);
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
    if (running && jobPhase === "calibration") { if (currentCopy) await currentCopy.catch(() => {}); }
    else if (running) await running;
    const shares = [...new Set((w.sources.length ? w.sources.map((k) => k.split("|")[0]) : state.shares))];
    const roots = [...new Set(w.sources.map((k) => k.split("|")[1]).filter(Boolean))];
    const listed: RemoteSub[] = [];
    for (const share of shares) listed.push(...(await listLights(conn, share, roots.length ? { roots } : {})));
    const fresh = newSubs(listed, state.watch!);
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
let running: Promise<void> | null = null;

/** Copy the job's remaining files off the ASIAIR (resumable), queue each as it lands, then drain the queue. */
function runJob(): Promise<void> {
  if (!running) running = runJobOnce().finally(() => { running = null; });
  return running;
}

async function runJobOnce() {
  const job = state.job;
  if (!job) return;
  const q = await getQueue();
  const left = () => jobSubs.filter((s) => !state.job!.copied.includes(subKey(s)));
  if (left().length && !conn) {
    set({ job: { ...state.job!, phase: "paused", pausedReason: "ASIAIR disconnected. Reconnect to copy the rest." } });
    await q.pump();
    set({ queue: queueSummary(q.items) });
    return;
  }
  // Lights first (pipelined read + upload), then calibration in the background: see pipeline.ts.
  const ok = await runLightsFirst(left(), {
    copy: async (remaining, phase) => {
      if (!conn) {
        set({ job: { ...state.job!, phase: "paused", pausedReason: "ASIAIR disconnected. Reconnect to copy the rest." } });
        return false;
      }
      set({ job: { ...state.job!, phase: "copying", pausedReason: null }, transfer: { ...initial.transfer, active: true, fileCount: remaining.length } });
      diag("phase_start", { jobId: job.id, phase, files: remaining.length });
      abort.aborted = false;
      try {
        jobPhase = phase;
        let results: Awaited<ReturnType<AsiairSync["syncOnce"]>> = [];
        if (phase === "lights") results = await getSync().syncOnce(remaining);
        else {
          for (const f of remaining) {
            if (watchBusy) await watchBusy.catch(() => {}); // a live-watch light goes first
            if (abort.aborted) break;
            currentCopy = getSync().syncOnce([f]);
            results.push(...(await currentCopy));
            currentCopy = null;
          }
        }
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
        // Usually the ASIAIR Wi-Fi dropped or iOS suspended the app: resume when the app is active again.
        diag("error", { jobId: job.id, where: "copy", error: (e as Error).message });
        set({ job: { ...state.job!, phase: "paused", pausedReason: (e as Error).message }, transfer: { ...state.transfer, active: false } });
        return false;
      }
    },
    drain: async (phase) => {
      // pump() may hand back a pass that is just finishing; go again while anything due is still queued.
      for (let i = 0; i < 100; i++) {
        const r = await q.pump();
        if (r.offline || !q.items.some((x) => x.state === "queued" && x.nextAt <= Date.now())) break;
      }
      set({ queue: queueSummary(q.items) });
      diag("phase_end", { jobId: job.id, phase });
    },
  });
  jobPhase = null;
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
