// App-wide ASIAIR controller: discovery, listing, download, live mode and the
// upload queue, exposed to screens through useAsiair().

import { useSyncExternalStore } from "react";
import { api, getServer, getToken } from "../../api";
import type { AsiairConnection } from "../connection";
import { discoverAsiair, DiscoveryStep } from "../discovery";
import { groupSubs, listLights, readHeaders, RemoteSub, SubGroup } from "../listing";
import { LiveWatcher } from "../live";
import { AsiairSync, Outcome } from "../sync";
import { httpSender, UploadItem, UploadQueue } from "../uploadQueue";
import { browseSmb, onInternetBack, wifiInfo, WifiInfo } from "./network";
import { asiairRoot, ExpoQueueStore, ExpoSyncStore, expoSink } from "./storage";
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
  transfer: { active: boolean; current: string | null; bytes: number; total: number; fileIndex: number; fileCount: number; results: { name: string; outcome: Outcome; detail?: string }[] };
  live: { on: boolean; share: string | null; target: string | null; intervalSec: number; ticks: number; lastTickAt: number | null; lastError: string | null };
  queue: { queued: number; uploading: number; done: number; failed: number; recent: UploadItem[] };
  partyId: string | null;
  stackId: string | null;
  stackName: string | null;
};

const initial: AsiairState = {
  phase: "idle", wifi: null, steps: [], host: null, via: null, shares: [], error: null,
  listing: false, groups: [], listedAt: null,
  transfer: { active: false, current: null, bytes: 0, total: 0, fileIndex: 0, fileCount: 0, results: [] },
  live: { on: false, share: null, target: null, intervalSec: 10, ticks: 0, lastTickAt: null, lastError: null },
  queue: { queued: 0, uploading: 0, done: 0, failed: 0, recent: [] },
  partyId: null, stackId: null, stackName: null,
};

let state = initial;
const listeners = new Set<() => void>();
function set(patch: Partial<AsiairState>) {
  state = { ...state, ...patch };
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
    // React Native FormData streams the file from disk by URI.
    filePart: (item) => ({ uri: item.localPath, name: item.filename, type: "application/fits" }),
  });
  queue = new UploadQueue(new ExpoQueueStore(), sender, {
    join: async (stackId) => { await api(`/api/stacks/${stackId}/join`, { method: "POST" }); },
    onChange: (items) => set({ queue: queueSummary(items) }),
  });
  await queue.init();
  set({ queue: queueSummary(queue.items) });
  stopNet ??= onInternetBack(() => { queue?.wake(); });
  return queue;
}

function getSync(): AsiairSync {
  if (!conn) throw new Error("Connect to the ASIAIR first");
  if (!sync) {
    sync = new AsiairSync(conn, new ExpoSyncStore(), expoSink, {
      localRoot: asiairRoot(),
      settleMs: 1500,
      signal: abort,
      onProgress: (p) => set({ transfer: { ...state.transfer, active: true, current: p.sub.name, bytes: p.bytes, total: p.total, fileIndex: p.fileIndex, fileCount: p.fileCount } }),
      onFileDone: async (entry, sub) => {
        if (!state.stackId) return; // copied to the phone; queued once a party stack is chosen
        const q = await getQueue();
        await q.enqueue({ sourceKey: entry.key, localPath: entry.localPath!, filename: sub.name, stackId: state.stackId, rig: "asiair" });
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
    set({ phase: "connected", host: found.host, via: found.via, shares: found.shares });
    return true;
  },

  async list(withHeaders = false) {
    if (!conn) throw new Error("Connect to the ASIAIR first");
    set({ listing: true, error: null });
    try {
      const all: RemoteSub[] = [];
      for (const share of state.shares) all.push(...(await listLights(conn, share)));
      if (withHeaders) await readHeaders(conn, all.slice(-50));
      set({ groups: groupSubs(all), listedAt: Date.now() });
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
  async usePartyStack(partyId: string, partyName?: string) {
    set({ partyId });
    const found = await api(`/api/stacks?party_id=${encodeURIComponent(partyId)}`);
    let stack = found.stacks?.[0];
    if (!stack) stack = await api("/api/stacks", { method: "POST", body: JSON.stringify({ name: partyName || "Star Party stack", party_id: Number(partyId) }) });
    else if (!stack.joined) await api(`/api/stacks/${stack.id}/join`, { method: "POST" });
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

  async disconnect() {
    await this.stopLive();
    if (conn) await conn.close().catch(() => {});
    conn = null;
    sync = null;
    set({ phase: "idle", host: null, via: null, shares: [], groups: [] });
  },
};

export function useAsiair(): AsiairState {
  return useSyncExternalStore(asiair.subscribe, asiair.get, asiair.get);
}
