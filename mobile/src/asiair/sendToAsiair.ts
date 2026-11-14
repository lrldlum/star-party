// Send to ASIAIR: copy a downloaded master back onto the member's own ASIAIR over the same LAN/SMB link the
// app pulls subs with. Writes into  StarParty/<party>/<target>/<target>_<filter>_masters_<yyyymmdd>.fits
// on the internal eMMC or the USB/SD share.
//
// Safety rules
//   * never overwrite: files are created with FILE_CREATE, then renamed with ReplaceIfExists = 0; a taken name
//     gets _2, _3, ... (auto-suffix);
//   * never delete anything on the ASIAIR except the ".part" temp file this send itself just created, and only
//     when the send fails part-way;
//   * check free space first (size + 8 MiB margin);
//   * only when the phone is on the ASIAIR's network, and only to the member's own (paired) ASIAIR.

import { AsiairConnection } from "./connection";
import { joinPath } from "./names";
import { SmbError, SmbLinkError, STATUS } from "./smb/client";

export type AsiairStorage = "emmc" | "usb";
export const STORAGE_SHARES: Record<AsiairStorage, string[]> = {
  emmc: ["EMMC Images", "Images", "Samba"],
  usb: ["Udisk Images"],
};
export const STORAGE_LABEL: Record<AsiairStorage, string> = { emmc: "ASIAIR internal storage (eMMC)", usb: "USB drive / SD card" };
export const FREE_MARGIN = 8 * 1024 * 1024;

/** What the writer needs from a share: the real SmbTree satisfies it; tests use a mock. */
export interface WriteHandle {
  write(offset: number, data: Uint8Array, onProgress?: (written: number) => void): Promise<void>;
  renameTo(path: string): Promise<void>;
  discard(): Promise<void>;
  close(): Promise<void>;
}
export interface WritableShare {
  ensureDir(path: string): Promise<void>;
  createNew(path: string): Promise<WriteHandle>;
  freeSpace(path?: string): Promise<{ free: number; total: number }>;
}

export type SendErrorKind = "not_on_network" | "not_your_asiair" | "disconnected" | "no_storage" | "no_space" | "read_only" | "denied" | "failed";
export class SendError extends Error {
  kind: SendErrorKind;
  constructor(kind: SendErrorKind, message: string) {
    super(message);
    this.kind = kind;
  }
}

export type SendItem = { party: string; target: string; filter: string; date: Date | string; data: Uint8Array; ext?: string };
export type SendProgress = { item: number; items: number; name: string; written: number; total: number; phase: "checking" | "writing" | "done" };
export type SentFile = { share: string; folder: string; path: string; name: string; bytes: number; suffixed: boolean };

/** Folder and file name segments: keep letters, digits, - and _, collapse the rest to _. */
export function safeSegment(s: string, fallback = "untitled"): string {
  const t = String(s ?? "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^_+|_+$/g, "");
  return (t || fallback).slice(0, 60);
}

export function yyyymmdd(d: Date | string): string {
  if (typeof d === "string" && /^\d{4}-?\d{2}-?\d{2}/.test(d)) return d.replace(/-/g, "").slice(0, 8);
  const x = typeof d === "string" ? new Date(d) : d;
  const p = (n: number) => String(n).padStart(2, "0");
  return `${x.getFullYear()}${p(x.getMonth() + 1)}${p(x.getDate())}`;
}

export function asiairFolder(party: string, target: string): string {
  return joinPath("StarParty", safeSegment(party, "party"), safeSegment(target, "target"));
}

export function masterName(target: string, filter: string, date: Date | string, ext = "fits", n = 1): string {
  const base = `${safeSegment(target, "target")}_${safeSegment(filter, "master")}_masters_${yyyymmdd(date)}`;
  return `${base}${n > 1 ? `_${n}` : ""}.${ext.replace(/^\./, "")}`;
}

function classify(e: unknown): SendError {
  if (e instanceof SendError) return e;
  if (e instanceof SmbLinkError) return new SendError("disconnected", "Lost the connection to your ASIAIR. Check you are still on its Wi-Fi and try again.");
  if (e instanceof SmbError) {
    if (e.status === STATUS.DISK_FULL) return new SendError("no_space", "Your ASIAIR storage filled up during the copy. Nothing was overwritten; free some space and try again.");
    if (e.status === STATUS.MEDIA_WRITE_PROTECTED) return new SendError("read_only", "That storage is write-protected (check the SD card lock).");
    if (e.status === STATUS.ACCESS_DENIED) return new SendError("denied", "Your ASIAIR refused the write. Turn on file sharing/write access in the ASIAIR app.");
    if (e.status === STATUS.BAD_NETWORK_NAME) return new SendError("no_storage", "That storage isn't available on your ASIAIR (no USB drive or SD card?).");
  }
  return new SendError("failed", `Couldn't write to your ASIAIR: ${(e as Error)?.message ?? e}`);
}

export type SendEnv = {
  /** True when the phone is on the ASIAIR's Wi-Fi (hotspot SSID ASIAIR_* or same LAN as the paired host). */
  onAsiairNetwork: () => Promise<boolean>;
  /** The member's paired ASIAIR host; a different host on the network is refused. */
  pairedHost: string | null;
  connection: Pick<AsiairConnection, "host"> & { withTree<T>(share: string, fn: (t: any) => Promise<T>): Promise<T> };
  storage: AsiairStorage;
  onProgress?: (p: SendProgress) => void;
  signal?: { aborted: boolean };
};

const MAX_SUFFIX = 99;

async function writeOne(t: WritableShare, folder: string, item: SendItem, idx: number, items: number, env: SendEnv): Promise<Omit<SentFile, "share">> {
  const ext = item.ext ?? "fits";
  const first = masterName(item.target, item.filter, item.date, ext);
  const tmp = joinPath(folder, `.${first}.${Math.random().toString(36).slice(2, 8)}.part`);
  const total = item.data.length;
  const h = await t.createNew(tmp);
  try {
    await h.write(0, item.data, (written) => {
      if (env.signal?.aborted) throw new SendError("failed", "Cancelled.");
      env.onProgress?.({ item: idx, items, name: first, written, total, phase: "writing" });
    });
    for (let n = 1; n <= MAX_SUFFIX; n++) {
      const name = masterName(item.target, item.filter, item.date, ext, n);
      try {
        await h.renameTo(joinPath(folder, name));
        await h.close();
        env.onProgress?.({ item: idx, items, name, written: total, total, phase: "done" });
        return { folder, path: joinPath(folder, name), name, bytes: total, suffixed: n > 1 };
      } catch (e) {
        if (!(e instanceof SmbError && e.status === STATUS.OBJECT_NAME_COLLISION)) throw e;
      }
    }
    throw new SendError("failed", `Too many files named ${first} already; rename some on the ASIAIR first.`);
  } catch (e) {
    await h.discard(); // only our own temp file
    throw classify(e);
  }
}

/** Copy one or more masters (Download all = several items) to the member's own ASIAIR. */
export async function sendToAsiair(items: SendItem[], env: SendEnv): Promise<SentFile[]> {
  if (!items.length) throw new SendError("failed", "Nothing to send.");
  if (!(await env.onAsiairNetwork().catch(() => false)))
    throw new SendError("not_on_network", "Join your ASIAIR's Wi-Fi (or the same network as it) to send masters to it.");
  if (!env.pairedHost) throw new SendError("not_your_asiair", "Pair your ASIAIR first (Profile → ASIAIR) so masters go only to your own device.");
  if (env.connection.host !== env.pairedHost)
    throw new SendError("not_your_asiair", "That ASIAIR isn't the one paired to your account. Masters only go to your own ASIAIR.");
  const need = items.reduce((a, it) => a + it.data.length, 0);
  let lastErr: SendError | null = null;
  for (const share of STORAGE_SHARES[env.storage]) {
    try {
      return await env.connection.withTree(share, async (t: WritableShare) => {
        env.onProgress?.({ item: 0, items: items.length, name: "", written: 0, total: need, phase: "checking" });
        const { free } = await t.freeSpace("");
        if (!Number.isFinite(free))
          throw new SendError("no_space", "Couldn't read the free space on your ASIAIR, so nothing was written. Check its storage in the ASIAIR app.");
        if (free < need + FREE_MARGIN) {
          const mb = (n: number) => `${(n / 1048576).toFixed(n < 10485760 ? 1 : 0)} MB`;
          throw new SendError("no_space", `Not enough space on your ASIAIR: needs ${mb(need)}, ${mb(Math.max(0, free))} free. Nothing was written.`);
        }
        const out: SentFile[] = [];
        for (let i = 0; i < items.length; i++) {
          const folder = asiairFolder(items[i].party, items[i].target);
          await t.ensureDir(folder);
          out.push({ share, ...(await writeOne(t, folder, items[i], i, items.length, env)) });
        }
        return out;
      });
    } catch (e) {
      const err = classify(e);
      if (err.kind !== "no_storage") throw err;
      lastErr = err; // try the next share name for this storage
    }
  }
  throw lastErr ?? new SendError("no_storage", "That storage isn't available on your ASIAIR.");
}
