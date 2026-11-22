// expo-file-system implementations of the sync and queue storage.
import { Directory, File, FileMode, Paths } from "expo-file-system";
import type { FileSink, SyncEntry, SyncStore } from "../sync";
import type { NativeUpload, QueueStore, UploadItem } from "../uploadQueue";

export function asiairRoot(): string {
  return new Directory(Paths.document, "asiair").uri.replace(/\/$/, "");
}

export const expoSink: FileSink = {
  async size(p) {
    const f = new File(p);
    return f.exists ? f.size : -1;
  },
  async append(p, bytes) {
    const f = new File(p);
    if (!f.exists) f.create({ intermediates: true } as any);
    const h = f.open(FileMode.Append);
    try {
      await h.writeBytes(bytes);
    } finally {
      h.close();
    }
  },
  async remove(p) {
    const f = new File(p);
    if (f.exists) f.delete();
  },
  async rename(from, to) {
    await new File(from).move(new File(to));
  },
  async mkdirp(d) {
    const dir = new Directory(d);
    if (!dir.exists) dir.create({ intermediates: true, idempotent: true });
  },
  async readRange(p, offset, n) {
    const h = new File(p).open(FileMode.ReadOnly);
    try {
      h.offset = offset;
      return await h.readBytes(n);
    } finally {
      h.close();
    }
  },
  async readHead(p, n) {
    const h = new File(p).open(FileMode.ReadOnly);
    try {
      h.offset = 0;
      return await h.readBytes(n);
    } finally {
      h.close();
    }
  },
};

function jsonFile(name: string) {
  const dir = new Directory(Paths.document, "asiair");
  if (!dir.exists) dir.create({ intermediates: true, idempotent: true });
  return new File(dir, name);
}

export class ExpoSyncStore implements SyncStore {
  private map = new Map<string, SyncEntry>();
  private file = jsonFile("sync-state.json");
  constructor() {
    if (this.file.exists) {
      try {
        for (const e of JSON.parse(this.file.textSync()) as SyncEntry[]) this.map.set(e.key, e);
      } catch {
        /* corrupt state: start over, files on disk are re-checked by size */
      }
    }
  }
  get(k: string) { return this.map.get(k); }
  set(e: SyncEntry) { this.map.set(e.key, { ...e }); }
  entries() { return [...this.map.values()]; }
  async flush() { this.file.write(JSON.stringify(this.entries())); }
}

export class ExpoQueueStore implements QueueStore {
  private file = jsonFile("upload-queue.json");
  async load(): Promise<UploadItem[]> {
    if (!this.file.exists) return [];
    try {
      return JSON.parse(await this.file.text());
    } catch {
      return [];
    }
  }
  async save(items: UploadItem[]) { this.file.write(JSON.stringify(items)); }
}

/** The multipart file part for one queued upload. React Native streams the file from disk by URI. */
export function filePartFor(item: UploadItem): any {
  return { uri: item.localPath, name: item.filename, type: "application/fits" };
}

/** The live folder watch's state (go-live time and seen-set), so a restart never sweeps in old subs. */
export const watchStore = {
  load(): any | null {
    const f = jsonFile("watch-state.json");
    if (!f.exists) return null;
    try { return JSON.parse(f.textSync()); } catch { return null; }
  },
  save(v: unknown) { jsonFile("watch-state.json").write(JSON.stringify(v)); },
};

/** The wizard upload job (and the subs it still has to copy), so the banner and the upload resume after a relaunch. */
export const jobStore = {
  load(): any | null {
    const f = jsonFile("job-state.json");
    if (!f.exists) return null;
    try { return JSON.parse(f.textSync()); } catch { return null; }
  },
  save(v: unknown) { jsonFile("job-state.json").write(JSON.stringify(v)); },
};

/**
 * Native multipart upload straight from the file on disk (expo-file-system), the fallback for a native file part
 * when RN's XMLHttpRequest is unavailable. Never goes through the global (expo/fetch) fetch.
 */
export const nativeUpload: NativeUpload = async (o) => {
  const FS = await import("expo-file-system/legacy");
  const task = FS.createUploadTask(o.url, o.fileUri, {
    httpMethod: "POST", uploadType: FS.FileSystemUploadType.MULTIPART, fieldName: o.fieldName, mimeType: o.mimeType,
    parameters: o.fields, headers: o.headers,
  }, (p) => o.onProgress?.(p.totalBytesSent, p.totalBytesExpectedToSend));
  o.signal?.addEventListener?.("abort", () => { void task.cancelAsync(); });
  const r = await task.uploadAsync();
  if (!r) throw new Error("cancelled");
  return { status: r.status, body: r.body };
};
