#!/usr/bin/env node
/**
 * Release checks for the default rig picture:
 *
 * 1. DENYLIST: the unlicensed ZWO / Sky-Watcher product photos (layout B test
 *    handoff, removed from the tree) and the v1 merlot/finned "red camera"
 *    stills from 61172f2 must never appear in any build or export, including
 *    preview and public mode. Identified by sha256.
 * 2. Flag hygiene: EXPO_PUBLIC_DEFAULT_RIG_PHOTO is preview-only (off by default).
 *    Enabling it outside preview needs Justin's OK for a public release.
 * 3. Our own generated images may live under mobile/assets/test-only/; any
 *    unlisted image there (or a known own-image sha256 outside that path,
 *    or in the web export) fails hygiene.
 *
 * --public: denylist + no non-preview profile sets the flag (own images may stay).
 * --eas: preview, or development* with ALLOW_TEST_RIG_PHOTOS=1 → hygiene; else --public.
 * --inspect-ipa, --eas-json, --repo, --scan as before.
 */
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, isAbsolute, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const { resolveEasBuildProfile } = createRequire(import.meta.url)("./testRigPhotoGuard.cjs");

export const TEST_ONLY_PREFIX = "mobile/assets/test-only/";
export const WEB_EXPORT = "backend/app/static/webapp";
export const IMAGE_RE = /\.(png|jpe?g|webp|gif|heic|heif|avif|bmp|tif|tiff)$/i;

/** Permanently denied: unlicensed ZWO / Sky-Watcher product shots, plus the v1 merlot/finned
 *  "red camera" stills from 61172f2 (replaced by v2 blue-steel). Identified by sha256. */
export const DENYLIST_SHA256 = {
  "2c0d9a2ce3088802ca2e5b46a4121496e5c8bcc27b2707dcc0bee5ec481796ba": "card_64.png",
  "cdaa3996735b43edc48dec9fc0aaba057a1f994d8445a211dd1404bdf9d58a47": "card_64@2x.png",
  "fc51092e88d5eade61a6884a740bfe024f0d6843426733e68d98179f4340abe2": "card_64@3x.png",
  "a42251ebe01b9823573d55ff15726ac1f941beacd8711d511e6deb6553f5a0e4": "header_36.png",
  "cd8de1660e86fbeec67c4bb3037cd44bba70f3c44cbbbc4bce7da0fe0b4a2f44": "header_36@2x.png",
  "c286e76796bf2c4d3df2ba91ea38662d96e6bfd9b4362cf3dc1c06c05cc8efa5": "header_36@3x.png",
  "80de5bc55c0bdc127aae030fb130f28ed841f2a6e3c49e6f78021fbdb4985c88": "profile_112.png",
  "d5579efdde6a977251cd1f7e94810d691eaa649c2ac18512df99f8534e1ad8f3": "profile_112@2x.png",
  "43c74e4bb5cd3fb299dd6679e04763d390313fbfdb4dc8f61d454d318ac2056a": "profile_112@3x.png",
  "42e691bfe18adb1439da8f3b51ad6e20039dae18252fc0595b8e1eb202124613": "stack_32.png",
  "353f13e6b81bbc6084b239543f32d32d555c630e1c8c7c8ccd9338ba1309368e": "stack_32@2x.png",
  "cc8b5ad0bca1ab28ef3fdda877e7f162c6152831c46c478abf1de6e1b50c3b69": "stack_32@3x.png",
  "4c2e295c102d6e8f531ec1a3c6adb90898db065ae119557099e37c093e37f2c8": "switcher_44.png",
  "7d94b7830b66c1d33a42f4a955bd2107a29236e67d9c60f4749dd5ec0e3ab566": "switcher_44@2x.png",
  "f2ea3b522b1e57db1c33d546a04b1b9f05ed160259b9f2df99724888ee368dc8": "switcher_44@3x.png",
  // v1 merlot/finned stills (61172f2). Distinct from the v2 allowlist.
  "7a5e5817d22f3f7c8c07fe26f7d084025614981dcd62036e0ca7eaa217576c6a": "v1_red_header_36.png",
  "ddbdbd15df3a764e8bdfbeabf94e17cea507c63e064cd976666154a9d7a1b9ab": "v1_red_header_36@2x.png",
  "fae2da1e3493a26da688cd161c9c32f0646e391ab7bd0a2024682b6dc57e7a80": "v1_red_header_36@3x.png",
  "016117b7d75ca986dc3085d948a594ef041dfe73b57afb43f4e514ed64dd9ca9": "v1_red_profile_112.png",
  "9161df6fe023f57dc07c9f868ffc8d41afc3e490291a9daa0e20c0dd975e6de6": "v1_red_profile_112@2x.png",
  "5ae8bba86339721bef5bd422e41c32a46458d199914956ad3514a7751e1c8c0f": "v1_red_profile_112@3x.png",
  "5f21de9fdb03f1538195f992576024031ab80461e6f95e427e6f0662f4be6d2b": "v1_red_rigcard_64_rounded14.png",
  "c140975350c4bdb14b8cb2e212629e661d7b95ed3f74667d7d2fd51ce7bc82e8": "v1_red_rigcard_64_rounded14@2x.png",
  "ca24d366a1377eb1a01e0c5ccc89e5a267f87deaa1cf12a308571fd3e3a3ade5": "v1_red_rigcard_64_rounded14@3x.png",
  "6ae6fe50d28b78e596334d5b6c9e9110128001af313633d8bb17d0def855c650": "v1_red_stack_32.png",
  "4e7c1375aca6afcf81abe695edab66a7ddb57e3e70e662e5b1853d7902c1a5c8": "v1_red_stack_32@2x.png",
  "931818a0173d119a8a1d120fa8e62d8a391bd059ec7de09d1bd5048c724d8bd0": "v1_red_stack_32@3x.png",
  "a0a02895127146b5d8da9f5aaf444caadbf7790a5f21fbc381b1bf741358d1a2": "v1_red_switcher_44.png",
  "4e04bdddbe1a0a927de373f3541cd5383d748f1fc013c91fc77f5efb22c72579": "v1_red_switcher_44@2x.png",
  "39d86446239ef78a9778eb4c1e590da2d49f2e8353fd8f2e36a502d8e5baf30a": "v1_red_switcher_44@3x.png",
};

/** Our own generated layout-B images, v2 blue-steel (default_gear_own / handoff_B), allowed only under test-only. */
export const ALLOWED_OWN_SHA256 = {
  "1d2dab17aa22a7c9b78e32555ae6f60abe16bb2ff905e5898341b58929ab4cf6": "rig_default_B_own_header_36.png",
  "89f646dfb1f784c1091001209f0eb68d1c0307e9a9c79f779746e8d5681598f7": "rig_default_B_own_header_36@2x.png",
  "c66a5f7009ed53a13255efe549ed5c09ce8c4a75962ea63ea7ab7d9a6e4b1bd4": "rig_default_B_own_header_36@3x.png",
  "a59fc9cce394bb450e6a24dcc598ed82ac424e3c6a7cf37bc2616030f1a4d5e0": "rig_default_B_own_profile_112.png",
  "e8ee6dccae6837860925215d4b610f9d8a62ac9404fda106a6896b6cb637bda4": "rig_default_B_own_profile_112@2x.png",
  "21553dd33db5eee522348ccdf318d875918a41741865135aa2b2ee3bd5c7f11b": "rig_default_B_own_profile_112@3x.png",
  "f1162287e9b1fd79d2a8a42ab640326689a2f742d74c9ec96eedde7ed8abec34": "rig_default_B_own_rigcard_64_rounded14.png",
  "a2dbc4227895be0ec29034dc07ad4b7442e0db96cc2a5022a17f8338e5cfc90d": "rig_default_B_own_rigcard_64_rounded14@2x.png",
  "4638e3180e178fcafabf854d26bf5ca27fc7fece1ed675deebf71654f5bb24d6": "rig_default_B_own_rigcard_64_rounded14@3x.png",
  "f1e496f9493c76281f511814e3427bc7fea90d381cfb35bf9a5ba922a13864df": "rig_default_B_own_stack_32.png",
  "3b6b190bb6957f16ce20b491271909573da421da1c1d934644429ebffad6c82c": "rig_default_B_own_stack_32@2x.png",
  "3834b8fbec74daa43a9c45e0d3896be39793ee4af55f9fe08f6be5ccea28648d": "rig_default_B_own_stack_32@3x.png",
  "dbc44cb294c8b3dc27a63a9d9f98493dfbc3e57f8fb7e1aa55d6b3c9ce41732d": "rig_default_B_own_switcher_44.png",
  "aaa41d9c45cb27f31941a0dc4ade98da57c50e26a391de1b5c880e15118de242": "rig_default_B_own_switcher_44@2x.png",
  "e5a84d2c41698333e1f16a7013280539a86ae7bb593c54afaf498d973e03ea1f": "rig_default_B_own_switcher_44@3x.png",
};

// Back-compat alias used by older tests (now the denylist).
export const KNOWN_SHA256 = DENYLIST_SHA256;

const SKIP = new Set(["node_modules", ".git", ".expo", "Pods", "DerivedData", "coverage", "__pycache__"]);

export function sha256File(p) {
  return createHash("sha256").update(readFileSync(p)).digest("hex");
}

export function repoRootFrom(start) {
  let d = start;
  for (let i = 0; i < 8; i++) {
    if (existsSync(join(d, "AGENTS.md")) && existsSync(join(d, "mobile"))) return d;
    const up = dirname(d);
    if (up === d) break;
    d = up;
  }
  return start;
}

/** True when dir is a mobile project root (monorepo mobile/ or a mobile-only EAS workdir). */
export function isMobileProjectRoot(dir) {
  return existsSync(join(dir, "eas.json")) && (existsSync(join(dir, "app.json")) || existsSync(join(dir, "app.config.ts")));
}

/**
 * Mobile project root for the checker / eas-build-pre-install hook.
 * `eas build --local` unpacks only the mobile project, so eas.json and
 * assets/test-only/ live at the workdir root, not at repo/mobile/.
 */
export function mobileRoot(repo) {
  if (isMobileProjectRoot(repo)) return repo;
  const nested = join(repo, "mobile");
  if (existsSync(nested)) return nested;
  return repo;
}

export function testOnlyDir(repo) {
  return join(mobileRoot(repo), "assets", "test-only");
}

export function inTestOnlyPath(rel) {
  const n = String(rel || "").split(sep).join("/");
  return n.includes("assets/test-only/") || n.startsWith("assets/test-only/");
}

export function parseArgs(argv = process.argv.slice(2)) {
  const out = { public: false, eas: false, inspectIpa: null, easJson: null, repo: null, scan: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--public") out.public = true;
    else if (a === "--eas") out.eas = true;
    else if (a === "--inspect-ipa") out.inspectIpa = argv[++i];
    else if (a === "--eas-json") out.easJson = argv[++i];
    else if (a === "--repo") out.repo = argv[++i];
    else if (a === "--scan") out.scan.push(argv[++i]);
    else if (a === "-h" || a === "--help") out.help = true;
    else throw new Error(`unknown arg: ${a}`);
  }
  return out;
}

export function profilesWithFlag(eas, { exceptPreview = true } = {}) {
  const hits = [];
  for (const [name, prof] of Object.entries(eas.build || {})) {
    if (exceptPreview && name === "preview") continue;
    const env = resolvedEasEnv(eas, name);
    if (Object.prototype.hasOwnProperty.call(env, "EXPO_PUBLIC_DEFAULT_RIG_PHOTO")) hits.push(name);
  }
  return hits;
}

/** Follow eas.json `extends` and merge env (later / child wins). */
export function resolvedEasEnv(eas, name, seen = new Set()) {
  const prof = (eas.build || {})[name] || {};
  if (seen.has(name)) return { ...(prof.env || {}) };
  seen.add(name);
  const parent = prof.extends ? resolvedEasEnv(eas, prof.extends, seen) : {};
  return { ...parent, ...(prof.env || {}) };
}

export function profileExtends(eas, name, target) {
  const seen = new Set();
  let cur = name;
  while (cur && !seen.has(cur)) {
    seen.add(cur);
    const next = (eas.build || {})[cur]?.extends;
    if (!next) return false;
    if (next === target) return true;
    cur = next;
  }
  return false;
}

/** Non-preview profiles that pin EAS_BUILD_PROFILE=preview or extend the preview profile. */
export function profilesMisusingPreview(eas) {
  const hits = [];
  for (const name of Object.keys(eas.build || {})) {
    if (name === "preview") continue;
    if (profileExtends(eas, name, "preview")) hits.push(name);
    else if (resolvedEasEnv(eas, name).EAS_BUILD_PROFILE === "preview") hits.push(name);
  }
  return hits;
}

export function isDevEasProfile(profile) {
  return profile === "development" || profile === "development-simulator";
}

/** @param {NodeJS.ProcessEnv | { EAS_BUILD_PROFILE?: string, ALLOW_TEST_RIG_PHOTOS?: string }} env */
export function easCheckMode(env = process.env, opts = {}) {
  const profile = resolveEasBuildProfile(env, opts);
  const allow = env.ALLOW_TEST_RIG_PHOTOS === "1";
  if (profile === "preview") return "hygiene";
  if (isDevEasProfile(profile) && allow) return "hygiene";
  return "public";
}

function shouldSkip(name) {
  return SKIP.has(name) || name.startsWith(".");
}

export function walkFiles(dir, acc = []) {
  if (!existsSync(dir)) return acc;
  let entries;
  try { entries = readdirSync(dir, { withFileTypes: true }); }
  catch { return acc; }
  for (const e of entries) {
    if (shouldSkip(e.name)) continue;
    const p = join(dir, e.name);
    if (e.isDirectory()) walkFiles(p, acc);
    else if (e.isFile()) acc.push(p);
  }
  return acc;
}

export function posixRel(repo, file) {
  return relative(repo, file).split(sep).join("/");
}

export function classifyHit(repo, file, hash, denylist = DENYLIST_SHA256) {
  const rel = isAbsolute(file) && file.startsWith(repo) ? posixRel(repo, file) : file.split(sep).join("/");
  const inTestOnly = inTestOnlyPath(rel);
  const inWeb = rel.includes(WEB_EXPORT) || rel.includes("static/webapp");
  const denied = !!denylist[hash];
  const own = !!ALLOWED_OWN_SHA256[hash];
  return { file, rel, hash, name: denylist[hash] || ALLOWED_OWN_SHA256[hash], inTestOnly, inWeb, denied, own };
}

export function findHashedPhotos(roots, repo, denylist = DENYLIST_SHA256) {
  const hits = [];
  for (const root of roots) {
    for (const f of walkFiles(root)) {
      let st;
      try { st = statSync(f); } catch { continue; }
      if (st.size < 50 || st.size > 5_000_000) continue;
      const hash = sha256File(f);
      if (denylist[hash] || ALLOWED_OWN_SHA256[hash]) hits.push(classifyHit(repo, f, hash, denylist));
    }
  }
  return hits;
}

export function findKnownPhotos(roots, repo) {
  return findHashedPhotos(roots, repo);
}

export function assetsPresentInRepo(repo) {
  return walkFiles(testOnlyDir(repo)).some((f) => IMAGE_RE.test(f));
}

export function unlistedTestOnlyImages(repo) {
  const dir = testOnlyDir(repo);
  const unlisted = [];
  for (const f of walkFiles(dir)) {
    // Documentation such as PROVENANCE.md is allowed; only images must be in the manifest.
    if (!IMAGE_RE.test(f)) continue;
    const hash = sha256File(f);
    if (ALLOWED_OWN_SHA256[hash]) continue;
    unlisted.push({ file: f, rel: posixRel(repo, f), hash });
  }
  return unlisted;
}

export function trackedEnvFlagViolations(repo) {
  const errors = [];
  let files = [];
  try {
    const out = execFileSync("git", ["-C", repo, "ls-files", "-z", "--", ".env", ".env.*", "**/.env", "**/.env.*"], {
      encoding: "buffer",
      stdio: ["ignore", "pipe", "ignore"],
    });
    files = out.toString("utf8").split("\0").filter(Boolean).filter((f) => !/(^|\/)\.env\.example$/.test(f));
  } catch {
    return errors;
  }
  for (const f of files) {
    let txt = "";
    try { txt = readFileSync(join(repo, f), "utf8"); } catch { continue; }
    if (/EXPO_PUBLIC_DEFAULT_RIG_PHOTO/.test(txt)) {
      errors.push(`tracked ${f} sets EXPO_PUBLIC_DEFAULT_RIG_PHOTO (flag must not come from a committed .env)`);
    }
  }
  return errors;
}

/**
 * @param {{ repo: string, easJson?: string | null, scan?: string[], publicMode?: boolean, denylist?: Record<string, string> }} opts
 */
export function checkTree({ repo, easJson = null, scan = [], publicMode = false, denylist = DENYLIST_SHA256 }) {
  const errors = [];
  const mobile = mobileRoot(repo);
  const easPath = easJson || join(mobile, "eas.json");
  const eas = JSON.parse(readFileSync(easPath, "utf8"));
  const flagged = profilesWithFlag(eas);
  if (flagged.length) {
    errors.push(`non-preview EAS profile(s) set EXPO_PUBLIC_DEFAULT_RIG_PHOTO: ${flagged.join(", ")}`);
  }
  const misusing = profilesMisusingPreview(eas);
  if (misusing.length) {
    errors.push(
      `non-preview EAS profile(s) pin EAS_BUILD_PROFILE=preview or extend the preview profile: ${misusing.join(", ")}`,
    );
  }
  const roots = [mobile, join(repo, "backend"), ...scan];
  const hits = findHashedPhotos(roots, repo, denylist);
  const denied = hits.filter((h) => h.denied);
  if (denied.length) {
    errors.push(
      "DENYLIST: unlicensed ZWO/Sky-Watcher test rig photos must not appear in any build or export:\n" +
        denied.map((h) => `  ${h.rel} (${h.name}, ${h.hash.slice(0, 12)}…)`).join("\n"),
    );
  }
  // The Sky / Bortle host pages (backend/app/static/host, live since d8ad94a) use two of our OWN renders as the
  // sample avatar. Own renders, not ZWO/Sky-Watcher photos (the denylist above still applies), and never in the app bundle.
  const OWN_ALLOWED = new Set(["backend/app/static/host/assets/av_justin_32.png", "backend/app/static/host/assets/av_justin_44.png"]);
  const ownOutside = hits.filter((h) => h.own && !h.inTestOnly && !OWN_ALLOWED.has(String(h.rel).replace(/\\/g, "/")));
  if (ownOutside.length) {
    errors.push(
      "own default-rig images found outside mobile/assets/test-only/:\n" +
        ownOutside.map((h) => `  ${h.rel} (${h.name}, ${h.hash.slice(0, 12)}…)`).join("\n"),
    );
  }
  const webHits = hits.filter((h) => h.inWeb);
  if (webHits.length) {
    errors.push("default rig photos are in the web export (must never be served live without the flag gate)");
  }
  const unlisted = unlistedTestOnlyImages(repo);
  if (unlisted.length) {
    errors.push(
      "unlisted image under mobile/assets/test-only/ (not in the manifest):\n" +
        unlisted.map((h) => `  ${h.rel} (${h.hash.slice(0, 12)}…)`).join("\n"),
    );
  }
  errors.push(...trackedEnvFlagViolations(repo));
  // publicMode no longer requires our own images to be deleted; the flag stays preview-only.
  return { ok: errors.length === 0, errors, hits, flagged, denied };
}

function unzipIpa(ipa) {
  const dir = mkdtempSync(join(tmpdir(), "sp-ipa-"));
  execFileSync("unzip", ["-qq", "-o", ipa, "-d", dir]);
  return dir;
}

export function inspectIpa(ipa, { publicMode = false } = {}) {
  if (!existsSync(ipa)) return { ok: false, errors: [`IPA not found: ${ipa}`], photos: [], denied: [], flag: false };
  const dir = unzipIpa(ipa);
  try {
    const files = walkFiles(dir);
    const photos = [];
    const denied = [];
    let flag = false;
    const needles = ["EXPO_PUBLIC_DEFAULT_RIG_PHOTO", "default-rig-b", "test-only/default-rig", "rig_default_B_own"];
    for (const f of files) {
      let st;
      try { st = statSync(f); } catch { continue; }
      if (st.size >= 50 && st.size <= 5_000_000) {
        const hash = sha256File(f);
        if (DENYLIST_SHA256[hash]) denied.push({ file: f, hash, name: DENYLIST_SHA256[hash] });
        if (ALLOWED_OWN_SHA256[hash]) photos.push({ file: f, hash, name: ALLOWED_OWN_SHA256[hash] });
      }
      if (st.size <= 80_000_000 && /\.(js|bundle|json|plist)$/i.test(f)) {
        const txt = readFileSync(f, "utf8");
        if (needles.some((n) => txt.includes(n))) flag = true;
      }
    }
    const errors = [];
    if (denied.length) {
      errors.push("DENYLIST: this IPA contains unlicensed ZWO/Sky-Watcher test rig photos.");
    }
    if (publicMode && (photos.length || flag)) {
      errors.push("BLOCKER: a public/non-preview IPA must not enable the default rig picture flag (needs Justin's OK).");
    }
    return { ok: errors.length === 0, errors, photos, denied, flag: flag || photos.length > 0, publicMode };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

function main(argv = process.argv.slice(2)) {
  const args = parseArgs(argv);
  if (args.help) {
    console.log("Usage: check-no-test-rig-photos.mjs [--public] [--eas] [--inspect-ipa FILE] [--eas-json FILE] [--repo DIR] [--scan DIR]");
    return 0;
  }
  const here = dirname(fileURLToPath(import.meta.url));
  const repo = args.repo || repoRootFrom(join(here, ".."));
  let publicMode = args.public;
  if (args.eas) {
    const mode = easCheckMode(process.env);
    publicMode = mode === "public";
    const profile = resolveEasBuildProfile(process.env);
    console.log(`EAS profile ${profile || "(unset)"}: ${mode} rules`);
  }

  if (args.inspectIpa) {
    const r = inspectIpa(args.inspectIpa, { publicMode });
    console.log(`IPA ${args.inspectIpa}: own=${r.photos.length} denylist=${r.denied.length} flag=${r.flag} publicMode=${!!publicMode}`);
    for (const p of r.denied) console.log(`  DENY ${p.name} ${p.hash}`);
    for (const p of r.photos) console.log(`  OWN  ${p.name} ${p.hash}`);
    if (!r.ok) {
      for (const e of r.errors) console.error(e);
      return 1;
    }
    return 0;
  }

  const r = checkTree({ repo, easJson: args.easJson, scan: args.scan, publicMode });
  if (!r.ok) {
    console.error("check-no-test-rig-photos FAILED:");
    for (const e of r.errors) console.error("- " + e);
    return 1;
  }
  console.log(
    publicMode
      ? "OK: denylist clean; no non-preview EAS profile sets the default-rig-photo flag."
      : "OK: denylist clean; own images (if present) only under mobile/assets/test-only/; flag only on the EAS preview profile; web export is clean.",
  );
  return 0;
}

const isMain = process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1];
if (isMain) process.exit(main());
export { main };
