// Walk the ASIAIR Light folders and group subs by target and night.

import type { AsiairConnection } from "./connection";
import { FITS_BLOCK, parseFitsHeader, SubMeta, subMeta } from "./fits";
import { CALIBRATION_ROOTS, calibrationKindOf, CalibrationKind, FrameType, isFitsName, isLightPath, joinPath, LIGHT_ROOTS, NameMeta, nightOf, parseAsiairName } from "./names";
import { SmbError, SmbTree, STATUS } from "./smb/client";

export type RemoteSub = {
  share: string;
  path: string; // share-relative, "/" separated
  name: string;
  root: string; // "Autorun/Light" or "Plan/Light"
  target: string;
  size: number;
  mtime: number;
  capturedAt: number;
  night: string;
  meta: NameMeta & SubMeta;
  headerRead?: boolean;
  frameType?: FrameType; // undefined = light
};

export type SubGroup = {
  key: string;
  target: string;
  night: string;
  count: number;
  bytes: number;
  newest: number;
  exposureSec: number;
  filters: string[];
  shares: string[];
  subs: RemoteSub[];
};

const MISSING = new Set<number>([STATUS.OBJECT_NAME_NOT_FOUND, STATUS.OBJECT_PATH_NOT_FOUND, STATUS.NOT_A_DIRECTORY]);

async function listOrEmpty(tree: SmbTree, path: string) {
  try {
    return await tree.listDir(path);
  } catch (e) {
    if (e instanceof SmbError && MISSING.has(e.status)) return [];
    throw e;
  }
}

export type ListOptions = { roots?: string[]; maxDepth?: number; target?: string };

/** Every light sub under the Light roots of one share. Read-only listing. */
export async function listLights(conn: AsiairConnection, share: string, opts: ListOptions = {}): Promise<RemoteSub[]> {
  const roots = opts.roots ?? LIGHT_ROOTS;
  const maxDepth = opts.maxDepth ?? 3;
  return conn.withTree(share, async (tree) => {
    const out: RemoteSub[] = [];
    const walk = async (root: string, rel: string, depth: number) => {
      const here = joinPath(root, rel);
      for (const e of await listOrEmpty(tree, here)) {
        const relPath = rel ? `${rel}/${e.name}` : e.name;
        const full = joinPath(root, relPath);
        if (e.isDirectory) {
          if (depth < maxDepth && isLightPath(`${full}/x.fit`)) await walk(root, relPath, depth + 1);
          continue;
        }
        if (!isLightPath(full)) continue;
        // A lights folder the member chose (not Autorun/Plan Light) is itself the target folder.
        const target = rel ? rel.split("/")[0] : LIGHT_ROOTS.includes(root) ? "Unsorted" : (root.split("/").filter(Boolean).pop() ?? "Unsorted");
        const meta = parseAsiairName(e.name);
        const capturedAt = meta.capturedAt ?? e.mtime;
        out.push({ share, path: full, name: e.name, root, target, size: e.size, mtime: e.mtime, capturedAt, night: nightOf(capturedAt), meta });
      }
    };
    for (const root of roots) {
      if (opts.target) await walk(root, opts.target, 1);
      else await walk(root, "", 0);
    }
    return out.sort((a, b) => a.path.localeCompare(b.path));
  });
}

export function groupSubs(subs: RemoteSub[]): SubGroup[] {
  const groups = new Map<string, SubGroup>();
  for (const s of subs) {
    const key = `${s.target}|${s.night}`;
    let g = groups.get(key);
    if (!g) {
      g = { key, target: s.target, night: s.night, count: 0, bytes: 0, newest: 0, exposureSec: 0, filters: [], shares: [], subs: [] };
      groups.set(key, g);
    }
    g.count++;
    g.bytes += s.size;
    g.newest = Math.max(g.newest, s.capturedAt, s.mtime);
    g.exposureSec += s.meta.exptime ?? 0;
    if (s.meta.filter && !g.filters.includes(s.meta.filter)) g.filters.push(s.meta.filter);
    if (!g.shares.includes(s.share)) g.shares.push(s.share);
    g.subs.push(s);
  }
  for (const g of groups.values()) g.subs.sort((a, b) => a.capturedAt - b.capturedAt || a.name.localeCompare(b.name));
  return [...groups.values()].sort((a, b) => b.newest - a.newest);
}

/**
 * Read EXPTIME, GAIN, FILTER, CCD-TEMP, DATE-OBS from the first header
 * block(s) only: one 2880-byte READ per sub, more only if END is not there.
 */
export async function readHeaders(conn: AsiairConnection, subs: RemoteSub[], maxBlocks = 6): Promise<void> {
  const byShare = new Map<string, RemoteSub[]>();
  for (const s of subs) byShare.set(s.share, [...(byShare.get(s.share) ?? []), s]);
  for (const [share, list] of byShare) {
    await conn.withTree(share, async (tree) => {
      for (const s of list) {
        const f = await tree.openRead(s.path);
        try {
          let buf = new Uint8Array(0);
          for (let b = 0; b < maxBlocks; b++) {
            const chunk = await f.read(b * FITS_BLOCK, FITS_BLOCK);
            if (!chunk.length) break;
            const next = new Uint8Array(buf.length + chunk.length);
            next.set(buf);
            next.set(chunk, buf.length);
            buf = next;
            const h = parseFitsHeader(buf);
            if (h.complete) {
              const m = subMeta(h.cards);
              s.meta = { ...s.meta, ...Object.fromEntries(Object.entries(m).filter(([, v]) => v !== undefined)) };
              if (m.dateObs) {
                const t = Date.parse(m.dateObs.endsWith("Z") ? m.dateObs : m.dateObs + "Z");
                if (Number.isFinite(t) && !s.meta.capturedAt) {
                  s.capturedAt = t;
                  s.night = nightOf(t);
                }
              }
              s.headerRead = true;
              break;
            }
          }
        } catch {
          // Not a FITS or half-written: leave the name-based metadata.
        } finally {
          await f.close();
        }
      }
    });
  }
}


/**
 * Calibration frames (flat/dark/bias/darkflat) in the ASIAIR calibration folders of one share. Read-only listing.
 * A file named or filed as a flat dark (DarkFlat_…, a DarkFlats folder) is a darkflat wherever it sits; Bias_/Dark_
 * frames at a flat's exposure become darkflats in tagFlatDarks (the ASIAIR has no flat-dark frame type).
 */
export async function listCalibration(conn: AsiairConnection, share: string, kinds: CalibrationKind[], maxDepth = 2,
  opts: { roots?: string[] } = {}): Promise<RemoteSub[]> {
  if (!kinds.length) return [];
  return conn.withTree(share, async (tree) => {
    const out: RemoteSub[] = [];
    const seen = new Set<string>();
    const walk = async (root: string, rel: string, depth: number, kind: CalibrationKind) => {
      for (const e of await listOrEmpty(tree, joinPath(root, rel))) {
        const relPath = rel ? `${rel}/${e.name}` : e.name;
        const full = joinPath(root, relPath);
        if (e.isDirectory) {
          if (depth < maxDepth) await walk(root, relPath, depth + 1, kind);
          continue;
        }
        // In a folder the member chose for this frame type, every FITS file is that type (a DarkFlat_ name still
        // counts as a dark flat in the bias & dark flats folder).
        let as: CalibrationKind | null;
        if (opts.roots) {
          const f = isFitsName(e.name) ? calibrationKindOf(full) : null;
          as = !isFitsName(e.name) ? null : f && kinds.includes(f) ? f : kinds[0];
        } else {
          const found = calibrationKindOf(full);
          as = found === "darkflat" && kinds.includes("darkflat") ? "darkflat" : found === kind ? kind : null;
        }
        if (!as || seen.has(full)) continue;
        seen.add(full);
        const meta = parseAsiairName(e.name);
        const capturedAt = meta.capturedAt ?? e.mtime;
        out.push({ share, path: full, name: e.name, root, target: `Calibration ${as}`, size: e.size, mtime: e.mtime,
          capturedAt, night: nightOf(capturedAt), meta, frameType: as });
      }
    };
    if (opts.roots) { for (const root of opts.roots) await walk(root, "", 0, kinds[0]); }
    else for (const kind of kinds) for (const root of CALIBRATION_ROOTS[kind]) await walk(root, "", 0, kind);
    return out.sort((a, b) => a.path.localeCompare(b.path));
  });
}

export type LightSource = { key: string; share: string; root: string; count: number; targets: string[] };

/** Where the lights live (share + Autorun/Plan root), for the wizard's Location step. */
export function lightSources(subs: RemoteSub[]): LightSource[] {
  const map = new Map<string, LightSource>();
  for (const s of subs) {
    const key = `${s.share}|${s.root}`;
    let src = map.get(key);
    if (!src) map.set(key, (src = { key, share: s.share, root: s.root, count: 0, targets: [] }));
    src.count++;
    if (!src.targets.includes(s.target)) src.targets.push(s.target);
  }
  return [...map.values()].sort((a, b) => b.count - a.count);
}

export type FolderEntry = { name: string; path: string };
/** Sub-folders of one folder on one share, for the folder picker, plus how many FITS files sit right there. */
export async function browseFolder(conn: AsiairConnection, share: string, folder: string): Promise<{ dirs: FolderEntry[]; fits: number }> {
  return conn.withTree(share, async (tree) => {
    const entries = await listOrEmpty(tree, folder);
    const dirs = entries.filter((e) => e.isDirectory && e.name && !e.name.startsWith("."))
      .map((e) => ({ name: e.name, path: joinPath(folder, e.name) }))
      .sort((a, b) => a.name.localeCompare(b.name));
    return { dirs, fits: entries.filter((e) => !e.isDirectory && isFitsName(e.name)).length };
  });
}
