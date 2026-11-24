// Web build only (Playwright QA in a browser): copied subs live in memory, since a browser has no app
// documents folder. Same exports as storage.ts. The iPhone app uses storage.ts (expo-file-system).
import { webStorageKey } from "../../storage/webProfile";
import type { FileSink, SyncEntry, SyncStore } from "../sync";
import type { NativeUpload, QueueStore, UploadItem } from "../uploadQueue";

const files = new Map<string, Uint8Array[]>();
const sizeOf = (p: string) => (files.get(p) ?? []).reduce((n, b) => n + b.length, 0);

export function asiairRoot(): string {
  return "memory://asiair";
}

export const expoSink: FileSink = {
  async size(p) { return files.has(p) ? sizeOf(p) : -1; },
  async append(p, bytes) {
    const list = files.get(p) ?? [];
    list.push(bytes.slice());
    files.set(p, list);
  },
  async remove(p) { files.delete(p); },
  async rename(from, to) {
    const list = files.get(from);
    if (list) { files.set(to, list); files.delete(from); }
  },
  async mkdirp() {},
  async readRange(p, offset, n) {
    const out = new Uint8Array(n);
    let at = 0, pos = 0;
    for (const part of files.get(p) ?? []) {
      const end = pos + part.length;
      if (end > offset && at < n) {
        const from = Math.max(0, offset - pos);
        const take = part.subarray(from, from + (n - at));
        out.set(take, at);
        at += take.length;
      }
      pos = end;
      if (at >= n) break;
    }
    return out.subarray(0, at);
  },
  async readHead(p, n) {
    const out = new Uint8Array(n);
    let at = 0;
    for (const part of files.get(p) ?? []) {
      if (at >= n) break;
      const take = part.subarray(0, n - at);
      out.set(take, at);
      at += take.length;
    }
    return out.subarray(0, at);
  },
};

export class ExpoSyncStore implements SyncStore {
  private map = new Map<string, SyncEntry>();
  get(k: string) { return this.map.get(k); }
  set(e: SyncEntry) { this.map.set(e.key, { ...e }); }
  entries() { return [...this.map.values()]; }
  async flush() {}
}

export class ExpoQueueStore implements QueueStore {
  private items: UploadItem[] = [];
  async load() { return this.items.map((i) => ({ ...i })); }
  async save(items: UploadItem[]) { this.items = items.map((i) => ({ ...i })); }
}

export function filePartFor(item: UploadItem): any {
  return new Blob((files.get(item.localPath) ?? []) as BlobPart[], { type: "application/fits" });
}

/** Web QA build: the watch state lives in localStorage (the phone keeps it in a file). */
export const watchStore = {
  load(): any | null {
    try { const v = globalThis.localStorage?.getItem(webStorageKey("st_watch_state")); return v ? JSON.parse(v) : null; } catch { return null; }
  },
  save(v: unknown) { try { globalThis.localStorage?.setItem(webStorageKey("st_watch_state"), JSON.stringify(v)); } catch { /* private mode */ } },
};

export const jobStore = {
  load(): any | null {
    try { const v = globalThis.localStorage?.getItem(webStorageKey("st_job_state")); return v ? JSON.parse(v) : null; } catch { return null; }
  },
  save(v: unknown) { try { globalThis.localStorage?.setItem(webStorageKey("st_job_state"), JSON.stringify(v)); } catch { /* private mode */ } },
};

/** Web QA build: files are Blobs in memory (sent with fetch + FormData); no native uploader. */
export const nativeUpload: NativeUpload | undefined = undefined;
