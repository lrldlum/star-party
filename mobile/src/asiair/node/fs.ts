// Node implementations of the storage interfaces (tests and a desktop runner).
import { promises as fsp, existsSync, readFileSync, writeFileSync } from "node:fs";
import type { FileSink, SyncEntry, SyncStore } from "../sync";
import type { QueueStore, UploadItem } from "../uploadQueue";

export const nodeSink: FileSink = {
  async size(p) {
    try {
      return (await fsp.stat(p)).size;
    } catch {
      return -1;
    }
  },
  async append(p, bytes) {
    await fsp.appendFile(p, bytes);
  },
  async readHead(p, n) {
    const h = await fsp.open(p, "r");
    try {
      const b = Buffer.alloc(n);
      const { bytesRead } = await h.read(b, 0, n, 0);
      return new Uint8Array(b.subarray(0, bytesRead));
    } finally {
      await h.close();
    }
  },
  // QA 263bb4b P3: the native sink (rn/storage.ts) has readRange, so a spilled light stream and calibration go over the
  // resumable stream protocol from the phone's copy. Without it here, Node e2e runs silently took the multipart
  // fallback and never exercised that path.
  async readRange(p, offset, n) {
    const h = await fsp.open(p, "r");
    try {
      const b = Buffer.alloc(n);
      let got = 0;
      while (got < n) {
        const { bytesRead } = await h.read(b, got, n - got, offset + got);
        if (!bytesRead) break;
        got += bytesRead;
      }
      return new Uint8Array(b.buffer, b.byteOffset, got);
    } finally {
      await h.close();
    }
  },
  async remove(p) {
    await fsp.rm(p, { force: true });
  },
  async rename(a, b) {
    await fsp.rename(a, b);
  },
  async mkdirp(d) {
    await fsp.mkdir(d, { recursive: true });
  },
};

export class JsonSyncStore implements SyncStore {
  private map = new Map<string, SyncEntry>();
  constructor(private file: string) {
    if (existsSync(file)) for (const e of JSON.parse(readFileSync(file, "utf8")) as SyncEntry[]) this.map.set(e.key, e);
  }
  get(k: string) { return this.map.get(k); }
  set(e: SyncEntry) { this.map.set(e.key, { ...e }); }
  entries() { return [...this.map.values()]; }
  async flush() { writeFileSync(this.file, JSON.stringify(this.entries())); }
}

export class JsonQueueStore implements QueueStore {
  constructor(private file: string) {}
  async load(): Promise<UploadItem[]> { return existsSync(this.file) ? JSON.parse(readFileSync(this.file, "utf8")) : []; }
  async save(items: UploadItem[]) { writeFileSync(this.file, JSON.stringify(items)); }
}
