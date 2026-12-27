import { Link, useRouter } from "expo-router";
import { useEffect, useRef, useState } from "react";
import type { FormEvent, PointerEvent as ReactPointerEvent } from "react";
import { api, ApiError } from "./api";
import { altaz, corners, deproject, lstDeg, offsetSphere, radecFromAltaz, screenPoint, twilight, visible } from "./astronomy";
import { assignColors, insidePolygon, mosaicPanels } from "./liveView";
import { listOpenParties } from "./parties";
import type { PartySummary } from "./parties";
import { fovFootprints, frameFootprints, frameKey, overlapIntersection, type SkyData, type SkyFrame } from "./sky";
import { fetchSurveyDataUrl } from "./skySurvey";

type Star = { ra: number; dec: number; magnitude: number; name?: string };
type Deep = { name: string; type?: string; ra: number; dec: number; size_arcmin?: number | null };
type Body = { name: string; ra: number; dec: number; altitude_deg?: number; type?: string; illumination?: number };
type Figure = { constellations: { name: string; lines: [number, number][][]; label: [number, number] }[]; milky_way: [number, number][][] };
type Rig = { id: number; name: string; computed?: { fov_deg?: [number, number] } };
type Card = { name: string; type?: string | null; magnitude?: number | null; size_arcmin?: number | null; ra: number; dec: number; rise?: string | null; transit?: string | null; set?: string | null; altitude_deg?: number | null; kind?: string };
type Track = { at: string[]; bodies: Record<string, [number, number][]> };

type World = {
  mode: "altaz" | "equatorial";
  alt: number; az: number; ra: number; dec: number; fov: number;
  hours: number;
  site: { latitude: number; longitude: number } | null;
  stars: Star[]; deep: Deep[]; figures: Figure | null; bodies: Body[]; track: Track | null;
  rigs: Rig[]; frames: SkyFrame[]; fovFrames: SkyFrame[]; sky: SkyData | null;
  framing: { ra?: number; dec?: number; rotation_deg?: number; mosaic_tile?: string | null } | null;
  showFrames: boolean; showFov: boolean; hidden: Set<string>; grid: boolean; names: boolean; milky: boolean;
  survey: HTMLImageElement | null; surveyKey: string;
  parties: PartySummary[];
  night: boolean; reduced: boolean; dirty: boolean; magLimit: number; slow: number;
};

const EMPTY: World = {
  mode: "altaz", alt: 45, az: 180, ra: 0, dec: 20, fov: 80, hours: 0, site: null,
  stars: [], deep: [], figures: null, bodies: [], track: null, rigs: [], frames: [], fovFrames: [], sky: null, framing: null,
  showFrames: false, showFov: false, hidden: new Set(), grid: true, names: true, milky: true, parties: [],
  survey: null, surveyKey: "",
  night: false, reduced: false, dirty: true, magLimit: 6.2, slow: 0,
};

function whenFrom(hours: number) {
  return new Date(Date.now() + hours * 3600 * 1000);
}

function bodiesNow(world: World, when: Date): Body[] {
  const track = world.track;
  if (!track?.at?.length) return world.bodies;
  const times = track.at.map((stamp) => Date.parse(stamp));
  const t = when.getTime();
  let index = 0;
  while (index < times.length - 2 && times[index + 1] < t) index += 1;
  const span = (times[index + 1] ?? times[index] + 1) - times[index] || 1;
  const frac = Math.min(1, Math.max(0, (t - times[index]) / span));
  return Object.keys(track.bodies).map((name) => {
    const left = track.bodies[name][index];
    const right = track.bodies[name][Math.min(index + 1, track.bodies[name].length - 1)];
    let dra = right[0] - left[0];
    if (dra > 180) dra -= 360;
    if (dra < -180) dra += 360;
    return { name, ra: ((left[0] + dra * frac) % 360 + 360) % 360, dec: left[1] + (right[1] - left[1]) * frac, type: name === "moon" ? "moon" : name === "sun" ? "star" : "planet" };
  });
}

function projectObject(world: World, ra: number, dec: number, when: Date, width: number, height: number) {
  if (world.mode === "equatorial") {
    const off = offsetSphere(dec, ra, world.dec, world.ra);
    return { ...off, ...screenPoint(off.east, off.north, width, height, world.fov) };
  }
  if (!world.site) return null;
  const horizontal = altaz(ra, dec, world.site.latitude, world.site.longitude, when);
  const off = offsetSphere(horizontal.altitude, horizontal.azimuth, world.alt, world.az);
  return { ...off, ...screenPoint(off.east, off.north, width, height, world.fov), altitude: horizontal.altitude };
}

function paint(canvas: HTMLCanvasElement, world: World) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const dpr = Math.min(window.devicePixelRatio || 1, world.slow > 2 ? 1 : 2);
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (width < 2 || height < 2) return;
  if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
  }
  const started = performance.now();
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const when = whenFrom(world.hours);
  const bodies = bodiesNow(world, when);
  const sun = bodies.find((body) => body.name === "sun");
  const sunAlt = world.site && sun ? altaz(sun.ra, sun.dec, world.site.latitude, world.site.longitude, when).altitude : -20;
  const band = twilight(sunAlt);
  const night = world.night;
  const sky = night ? "#140000" : band === "day" ? "#7ea4c4" : band === "civil" ? "#3d5f86" : band === "nautical" ? "#1b3354" : "#070c16";
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, width, height);
  if (world.survey && world.mode === "equatorial" && world.fov <= 16) {
    ctx.globalAlpha = night ? 0.55 : 0.92;
    ctx.drawImage(world.survey, 0, 0, width, height);
    ctx.globalAlpha = 1;
  }
  const ink = night ? "#ff5a5a" : "#d5e4f2";
  const accent = night ? "#ff2a2a" : "#F2A65E";
  ctx.lineWidth = 1;
  if (world.milky && world.figures) {
    ctx.strokeStyle = night ? "rgba(255,40,40,.35)" : "rgba(186, 206, 230, .28)";
    ctx.lineWidth = Math.max(6, 18 * (40 / world.fov));
    for (const line of world.figures.milky_way) {
      ctx.beginPath();
      line.forEach(([ra, dec], index) => {
        const point = projectObject(world, ra, dec, when, width, height);
        if (!point || !visible(point.sep, world.fov)) return;
        if (index === 0) ctx.moveTo(point.x, point.y);
        else ctx.lineTo(point.x, point.y);
      });
      ctx.stroke();
    }
  }
  if (world.grid) {
    ctx.strokeStyle = night ? "rgba(255,60,60,.35)" : "rgba(33,220,232,.28)";
    ctx.lineWidth = 1;
    const trace = (samples: { ra: number; dec: number; alt?: number; az?: number }[]) => {
      let open = false;
      ctx.beginPath();
      for (const sample of samples) {
        const point = sample.alt == null
          ? projectObject(world, sample.ra, sample.dec, when, width, height)
          : (() => {
            const off = offsetSphere(sample.alt, sample.az || 0, world.alt, world.az);
            return { ...off, ...screenPoint(off.east, off.north, width, height, world.fov) };
          })();
        if (!point || !visible(point.sep, world.fov)) { open = false; continue; }
        if (!open) ctx.moveTo(point.x, point.y);
        else ctx.lineTo(point.x, point.y);
        open = true;
      }
      ctx.stroke();
    };
    if (world.mode === "equatorial") {
      for (let dec = -60; dec <= 60; dec += 30) trace(Array.from({ length: 91 }, (_, i) => ({ ra: i * 4, dec })));
      for (let ra = 0; ra < 360; ra += 30) trace(Array.from({ length: 31 }, (_, i) => ({ ra, dec: -75 + i * 5 })));
    } else {
      for (let alt = 0; alt <= 60; alt += 30) trace(Array.from({ length: 73 }, (_, i) => ({ ra: 0, dec: 0, alt, az: i * 5 })));
      for (let az = 0; az < 360; az += 45) trace(Array.from({ length: 16 }, (_, i) => ({ ra: 0, dec: 0, alt: i * 5, az })));
    }
  }
  if (world.figures) {
    ctx.strokeStyle = night ? "rgba(255,80,80,.7)" : "rgba(170, 196, 214, .75)";
    ctx.fillStyle = ink;
    ctx.font = "12px system-ui, sans-serif";
    ctx.lineWidth = 1;
    for (const figure of world.figures.constellations) {
      for (const segment of figure.lines) {
        const a = projectObject(world, segment[0][0], segment[0][1], when, width, height);
        const b = projectObject(world, segment[1][0], segment[1][1], when, width, height);
        if (!a || !b || !visible(a.sep, world.fov) || !visible(b.sep, world.fov)) continue;
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
      }
      if (world.names && world.fov < 140) {
        const label = projectObject(world, figure.label[0], figure.label[1], when, width, height);
        if (label && visible(label.sep, world.fov)) ctx.fillText(figure.name, label.x + 4, label.y);
      }
    }
  }
  ctx.fillStyle = night ? "#ff8080" : "#f4f7fb";
  for (const star of world.stars) {
    if (star.magnitude > world.magLimit) continue;
    const point = projectObject(world, star.ra, star.dec, when, width, height);
    if (!point || !visible(point.sep, world.fov)) continue;
    const radius = Math.max(0.6, Math.min(3.4, 3.6 - star.magnitude * 0.48));
    ctx.globalAlpha = night ? 0.9 : Math.max(0.35, 1 - star.magnitude / 8);
    ctx.fillRect(point.x - radius, point.y - radius, radius * 2, radius * 2);
    ctx.globalAlpha = 1;
    if (world.names && star.name && star.magnitude < 2.2 && world.fov < 100) {
      ctx.fillStyle = accent;
      ctx.fillText(star.name, point.x + 4, point.y - 4);
      ctx.fillStyle = night ? "#ff8080" : "#f4f7fb";
    }
  }
  ctx.strokeStyle = accent;
  for (const object of world.deep) {
    const point = projectObject(world, object.ra, object.dec, when, width, height);
    if (!point || !visible(point.sep, world.fov)) continue;
    const size = Math.max(3, Math.min(28, ((object.size_arcmin || 5) / 60) / world.fov * Math.min(width, height)));
    ctx.globalAlpha = 0.8;
    ctx.strokeRect(point.x - size / 2, point.y - size / 3, size, size * 0.66);
    ctx.globalAlpha = 1;
    if (world.names && world.fov < 50) ctx.fillText(object.name, point.x + size / 2 + 2, point.y);
  }
  const overlay = [
    ...(world.showFov ? world.fovFrames : []),
    ...(world.showFrames ? world.frames : []),
  ];
  const colors = assignColors(overlay.map(frameKey));
  if (overlay.length >= 2 && world.sky?.center) {
    const hit = overlapIntersection(overlay.filter((frame) => !world.hidden.has(frameKey(frame))), world.sky.center.ra, world.sky.center.dec);
    if (hit.corners.length >= 3) {
      ctx.fillStyle = night ? "rgba(255,80,80,.22)" : "rgba(255,255,255,.22)";
      ctx.beginPath();
      hit.corners.forEach(([ra, dec], index) => {
        const point = projectObject(world, ra, dec, when, width, height);
        if (!point) return;
        if (index === 0) ctx.moveTo(point.x, point.y);
        else ctx.lineTo(point.x, point.y);
      });
      ctx.closePath();
      ctx.fill();
    }
  }
  if (world.showFov || world.showFrames) {
    for (const frame of overlay) {
      const key = frameKey(frame);
      if (world.hidden.has(key) || !frame.corners) continue;
      ctx.strokeStyle = colors[key] || accent;
      ctx.setLineDash(frame.source === "solved" ? [] : [4, 4]);
      ctx.lineWidth = frame.source === "fov" ? 1.5 : 2;
      ctx.beginPath();
      frame.corners.forEach(([ra, dec], index) => {
        const point = projectObject(world, ra, dec, when, width, height);
        if (!point) return;
        if (index === 0) ctx.moveTo(point.x, point.y);
        else ctx.lineTo(point.x, point.y);
      });
      ctx.closePath();
      ctx.stroke();
      ctx.setLineDash([]);
      const labelAt = projectObject(world, frame.corners[0][0], frame.corners[0][1], when, width, height);
      if (labelAt) {
        ctx.fillStyle = colors[key] || accent;
        ctx.fillText(`${frame.name || frame.member}${frame.source === "fov" ? " · FOV" : ""}`, labelAt.x + 4, labelAt.y - 4);
      }
    }
  }
  const center = world.mode === "equatorial"
    ? { ra: world.ra, dec: world.dec }
    : world.site ? radecFromAltaz(world.alt, world.az, world.site.latitude, lstDeg(when, world.site.longitude)) : null;
  if (center) {
    for (const rig of world.rigs) {
      const fov = rig.computed?.fov_deg;
      if (!fov) continue;
      const ring = corners(center.ra, center.dec, 0, fov[0], fov[1]);
      ctx.strokeStyle = accent;
      ctx.setLineDash([2, 3]);
      ctx.beginPath();
      ring.forEach((pair, index) => {
        const point = projectObject(world, pair[0], pair[1], when, width, height);
        if (!point) return;
        if (index === 0) ctx.moveTo(point.x, point.y);
        else ctx.lineTo(point.x, point.y);
      });
      ctx.closePath();
      ctx.stroke();
      ctx.setLineDash([]);
    }
    if (world.framing?.ra != null && world.framing.dec != null) {
      const fov = world.rigs[0]?.computed?.fov_deg || [1, 0.7];
      const lock = corners(world.framing.ra, world.framing.dec, world.framing.rotation_deg || 0, fov[0], fov[1]);
      strokeRing(ctx, lock, world, when, width, height, "#f2a65e");
      for (const panel of mosaicPanels(world.framing.mosaic_tile, fov[0], fov[1])) {
        const [ra, dec] = deproject(panel.dXi, panel.dEta, world.framing.ra, world.framing.dec);
        strokeRing(ctx, corners(ra, dec, world.framing.rotation_deg || 0, fov[0], fov[1]), world, when, width, height, accent);
      }
    }
  }
  for (const party of world.parties) {
    const target = party.target;
    if (!target || target.ra == null || target.dec == null) continue;
    const point = projectObject(world, target.ra, target.dec, when, width, height);
    if (!point || !visible(point.sep, world.fov)) continue;
    ctx.fillStyle = accent;
    ctx.beginPath();
    ctx.arc(point.x, point.y, 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = ink;
    ctx.fillText(party.name || target.name, point.x + 8, point.y - 6);
  }
  for (const body of bodies) {
    if (body.name === "sun") continue;
    const point = projectObject(world, body.ra, body.dec, when, width, height);
    if (!point || !visible(point.sep, world.fov)) continue;
    ctx.fillStyle = body.name === "moon" ? (night ? "#ffb0b0" : "#f4f1e4") : accent;
    ctx.beginPath();
    ctx.arc(point.x, point.y, body.name === "moon" ? 7 : 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = ink;
    ctx.fillText(body.name, point.x + 8, point.y + 4);
  }
  if (world.mode === "altaz") {
    ctx.strokeStyle = night ? "#ff2020" : "#8fd8c8";
    ctx.beginPath();
    for (let az = 0; az <= 360; az += 3) {
      const off = offsetSphere(0, az, world.alt, world.az);
      const point = screenPoint(off.east, off.north, width, height, world.fov);
      if (!visible(off.sep, world.fov)) continue;
      ctx.lineTo(point.x, point.y);
    }
    ctx.stroke();
    ctx.fillStyle = ink;
    for (const [az, label] of [[0, "N"], [90, "E"], [180, "S"], [270, "W"]] as const) {
      const off = offsetSphere(2, az, world.alt, world.az);
      if (!visible(off.sep, world.fov)) continue;
      const point = screenPoint(off.east, off.north, width, height, world.fov);
      ctx.fillText(label, point.x - 4, point.y);
    }
  }
  const elapsed = performance.now() - started;
  if (elapsed > 18) world.slow = Math.min(8, world.slow + 1);
  else world.slow = Math.max(0, world.slow - 1);
  world.magLimit = world.slow > 3 ? 4.2 : world.fov > 100 ? 4.8 : 6.2;
}

function strokeRing(ctx: CanvasRenderingContext2D, ring: [number, number][], world: World, when: Date, width: number, height: number, color: string) {
  ctx.strokeStyle = color;
  ctx.beginPath();
  ring.forEach((pair, index) => {
    const point = projectObject(world, pair[0], pair[1], when, width, height);
    if (!point) return;
    if (index === 0) ctx.moveTo(point.x, point.y);
    else ctx.lineTo(point.x, point.y);
  });
  ctx.closePath();
  ctx.stroke();
}

export function StarboardSky({ partyId: partyIdProp }: { partyId?: string }) {
  const [partyId, setPartyId] = useState(partyIdProp && /^\d+$/.test(partyIdProp) ? partyIdProp : "");
  useEffect(() => {
    if (partyIdProp && /^\d+$/.test(partyIdProp)) {
      setPartyId(partyIdProp);
      return;
    }
    let stop = false;
    api("/api/parties/current").then((cur) => {
      const id = String(cur?.party?.id ?? cur?.id ?? "");
      if (!stop && /^\d+$/.test(id)) setPartyId(id);
    }).catch(() => {});
    return () => { stop = true; };
  }, [partyIdProp]);
  const router = useRouter();
  const canvas = useRef<HTMLCanvasElement>(null);
  const world = useRef<World>({ ...EMPTY, hidden: new Set() });
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const pinch = useRef<number | null>(null);
  const [notice, setNotice] = useState("");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Card[]>([]);
  const [card, setCard] = useState<Card | null>(null);
  const [parties, setParties] = useState<PartySummary[]>([]);
  const [hours, setHours] = useState(0);
  const [mode, setMode] = useState<"altaz" | "equatorial">("altaz");
  const [showFrames, setShowFrames] = useState(false);
  const [showFov, setShowFov] = useState(Boolean(partyId));
  const [grid, setGrid] = useState(true);
  const [names, setNames] = useState(true);
  const [milky, setMilky] = useState(true);
  const [frameList, setFrameList] = useState<SkyFrame[]>([]);
  const [hidden, setHidden] = useState<string[]>([]);

  useEffect(() => {
    const media = matchMedia("(prefers-reduced-motion: reduce)");
    const root = document.documentElement;
    const sync = () => {
      world.current.night = root.classList.contains("night");
      world.current.reduced = media.matches;
      world.current.dirty = true;
    };
    sync();
    const observer = new MutationObserver(sync);
    observer.observe(root, { attributes: true, attributeFilter: ["class"] });
    media.addEventListener("change", sync);
    return () => { observer.disconnect(); media.removeEventListener("change", sync); };
  }, []);

  useEffect(() => {
    let stop = false;
    async function load() {
      try {
        const [chart, figures, stars, deep, rigs, open] = await Promise.all([
          api("/api/sky/chart"),
          api("/api/sky/figures"),
          api("/api/sky/stars?max_mag=6.5"),
          api("/api/sky/deep?min_arcmin=8&limit=500"),
          api("/api/me/rigs").catch(() => ({ rigs: [] })),
          listOpenParties().catch(() => [] as PartySummary[]),
        ]);
        if (stop) return;
        const site = chart.site?.available ? { latitude: chart.site.latitude, longitude: chart.site.longitude } : null;
        world.current = {
          ...world.current,
          site, stars: stars.stars || [], deep: deep.objects || [], figures,
          bodies: chart.bodies || [], track: chart.track || null, rigs: rigs.rigs || [],
          parties: open, dirty: true,
          mode: site ? world.current.mode : "equatorial",
        };
        if (!site) setMode("equatorial");
        setParties(open);
        setNotice(site ? "" : "Add a location on your profile to turn on altitude. The chart stays equatorial.");
      } catch (error) {
        if (!stop) setNotice(error instanceof ApiError && error.status === 401 ? "Sign in to open the sky." : "The sky catalog could not be loaded.");
      }
    }
    void load();
    return () => { stop = true; };
  }, []);

  useEffect(() => {
    if (!partyId) return undefined;
    let stop = false;
    async function loadParty() {
      try {
        const [sky, framing] = await Promise.all([
          api(`/api/parties/${encodeURIComponent(partyId!)}/sky`),
          api(`/api/parties/${encodeURIComponent(partyId!)}/framing`).catch(() => ({ framing: null })),
        ]);
        if (stop) return;
        const frames = frameFootprints(sky);
        world.current.frames = frames;
        world.current.fovFrames = fovFootprints(sky);
        world.current.sky = sky;
        world.current.framing = framing.framing || null;
        if (sky.center) {
          world.current.ra = sky.center.ra;
          world.current.dec = sky.center.dec;
          world.current.mode = "equatorial";
          world.current.fov = Math.min(world.current.fov, 8);
        }
        world.current.dirty = true;
        setFrameList(frames);
        if (sky.center) setMode("equatorial");
        setShowFov(true);
      } catch { /* a party sky is optional */ }
    }
    void loadParty();
    const timer = setInterval(loadParty, 15000);
    return () => { stop = true; clearInterval(timer); };
  }, [partyId]);

  useEffect(() => {
    world.current.mode = mode;
    world.current.hours = hours;
    world.current.showFrames = showFrames;
    world.current.showFov = showFov;
    world.current.grid = grid;
    world.current.names = names;
    world.current.milky = milky;
    world.current.hidden = new Set(hidden);
    world.current.dirty = true;
  }, [mode, hours, showFrames, showFov, grid, names, milky, hidden]);

  useEffect(() => {
    const node = canvas.current;
    if (!node) return undefined;
    let stop = false;
    const tick = () => {
      const current = world.current;
      if (current.mode !== "equatorial" || current.fov > 16) {
        if (current.survey) { current.survey = null; current.surveyKey = ""; current.dirty = true; }
        return;
      }
      const width = Math.max(32, Math.round(node.clientWidth));
      const height = Math.max(32, Math.round(node.clientHeight));
      const hipsFov = current.fov * Math.max(width, height) / Math.max(1, Math.min(width, height));
      const key = `${current.ra.toFixed(4)}:${current.dec.toFixed(4)}:${hipsFov.toFixed(3)}:${width}x${height}`;
      if (key === current.surveyKey) return;
      current.surveyKey = key;
      void fetchSurveyDataUrl(current.ra, current.dec, hipsFov, width, height).then((uri) => {
        if (stop || world.current.surveyKey !== key) return;
        if (!uri) { world.current.survey = null; world.current.dirty = true; return; }
        const image = new Image();
        image.onload = () => {
          if (stop || world.current.surveyKey !== key) return;
          world.current.survey = image;
          world.current.dirty = true;
        };
        image.onerror = () => { world.current.survey = null; world.current.dirty = true; };
        image.src = uri;
      });
    };
    tick();
    const timer = setInterval(tick, 800);
    return () => { stop = true; clearInterval(timer); };
  }, []);

  useEffect(() => {
    const node = canvas.current;
    if (!node) return undefined;
    const onWheel = (event: globalThis.WheelEvent) => {
      event.preventDefault();
      world.current.fov = Math.min(160, Math.max(2, world.current.fov * (event.deltaY > 0 ? 1.08 : 0.92)));
      world.current.dirty = true;
    };
    node.addEventListener("wheel", onWheel, { passive: false });
    let frame = 0;
    const loop = () => {
      if (world.current.dirty && canvas.current) {
        paint(canvas.current, world.current);
        world.current.dirty = false;
      }
      frame = requestAnimationFrame(loop);
    };
    frame = requestAnimationFrame(loop);
    const clock = setInterval(() => {
      if (world.current.hours === 0) world.current.dirty = true;
    }, world.current.reduced ? 60000 : 1000);
    const resize = () => { world.current.dirty = true; };
    window.addEventListener("resize", resize);
    return () => { cancelAnimationFrame(frame); clearInterval(clock); window.removeEventListener("resize", resize); node.removeEventListener("wheel", onWheel); };
  }, []);

  function zoomAt(factor: number) {
    world.current.fov = Math.min(160, Math.max(2, world.current.fov * factor));
    world.current.dirty = true;
  }

  function onPointerDown(event: ReactPointerEvent<HTMLCanvasElement>) {
    event.currentTarget.setPointerCapture(event.pointerId);
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()];
      pinch.current = Math.hypot(a.x - b.x, a.y - b.y);
    }
  }

  function onPointerMove(event: ReactPointerEvent<HTMLCanvasElement>) {
    const previous = pointers.current.get(event.pointerId);
    if (!previous) return;
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pointers.current.size >= 2 && pinch.current) {
      const [a, b] = [...pointers.current.values()];
      const distance = Math.hypot(a.x - b.x, a.y - b.y);
      zoomAt(pinch.current / distance);
      pinch.current = distance;
      return;
    }
    const node = canvas.current;
    if (!node) return;
    const dx = event.clientX - previous.x;
    const dy = event.clientY - previous.y;
    const scale = world.current.fov / Math.max(node.clientHeight, 1);
    if (world.current.mode === "equatorial") {
      world.current.ra = (world.current.ra - dx * scale / Math.max(Math.cos(world.current.dec * Math.PI / 180), 0.2) + 360) % 360;
      world.current.dec = Math.max(-85, Math.min(85, world.current.dec + dy * scale));
    } else {
      world.current.az = (world.current.az - dx * scale + 360) % 360;
      world.current.alt = Math.max(-5, Math.min(88, world.current.alt + dy * scale));
    }
    world.current.dirty = true;
  }

  function onPointerUp(event: ReactPointerEvent<HTMLCanvasElement>) {
    const start = pointers.current.get(event.pointerId);
    pointers.current.delete(event.pointerId);
    pinch.current = null;
    if (!start || Math.hypot(event.clientX - start.x, event.clientY - start.y) > 6) return;
    const node = canvas.current;
    if (!node) return;
    const rect = node.getBoundingClientRect();
    const hit = hitTest(world.current, event.clientX - rect.left, event.clientY - rect.top, node.clientWidth, node.clientHeight);
    if (hit) void openObject(hit);
  }

  async function openObject(hit: { name: string; ra: number; dec: number; kind?: string }) {
    if (hit.kind === "party") {
      router.push(`/party/${hit.name}`);
      return;
    }
    try {
      const response = await api(`/api/sky/object?q=${encodeURIComponent(hit.name)}&at=${encodeURIComponent(whenFrom(world.current.hours).toISOString())}`);
      setCard(response.object);
      world.current.ra = response.object.ra;
      world.current.dec = response.object.dec;
      world.current.fov = Math.min(world.current.fov, 40);
      world.current.dirty = true;
    } catch {
      setCard({ name: hit.name, ra: hit.ra, dec: hit.dec, type: hit.kind || "object" });
    }
  }

  async function onSearch(event: FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    try {
      const response = await api(`/api/sky/search?q=${encodeURIComponent(query.trim())}`);
      setResults(response.results || []);
      setNotice(response.results?.length ? "" : "Nothing in the catalog matches that name.");
    } catch {
      setNotice("Search is unavailable.");
    }
  }

  const colors = assignColors(frameList.map(frameKey));
  const matches = parties.filter((party) => card && party.target && (
    party.target.name.toLowerCase().includes(card.name.toLowerCase().slice(0, 12))
    || (party.target.ra != null && Math.abs(party.target.ra - card.ra) < 1 && Math.abs((party.target.dec || 0) - card.dec) < 1)
  ));

  return (
    <main className="sb-page sb-sky" data-testid="starboard-sky">
      <header className="sb-sky-bar">
        <div>
          <h1>Sky</h1>
          <p>{world.current.site ? "Altitude uses your saved area, rounded to half a degree." : "Equatorial chart"}</p>
        </div>
        <form onSubmit={onSearch} className="sb-sky-search">
          <label htmlFor="sb-sky-q">Search</label>
          <input id="sb-sky-q" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="M42, Vega, NGC 1976" />
          <button className="sb-button" type="submit">Search</button>
        </form>
      </header>
      <div className="sb-sky-tools">
        <button type="button" className="sb-button" aria-pressed={mode === "altaz"} onClick={() => setMode("altaz")} disabled={!world.current.site}>Alt-Az</button>
        <button type="button" className="sb-button" aria-pressed={mode === "equatorial"} onClick={() => setMode("equatorial")}>Equatorial</button>
        <button type="button" className="sb-button" aria-pressed={grid} onClick={() => setGrid(!grid)}>Grid</button>
        <button type="button" className="sb-button" aria-pressed={names} onClick={() => setNames(!names)}>Names</button>
        <button type="button" className="sb-button" aria-pressed={milky} onClick={() => setMilky(!milky)}>Milky Way</button>
        <button type="button" className="sb-button" aria-pressed={showFov} onClick={() => setShowFov(!showFov)} data-testid="sky-toggle-fov">FOV</button>
        <button type="button" className="sb-button" aria-pressed={showFrames} onClick={() => setShowFrames(!showFrames)} data-testid="sky-toggle-frames">Frames</button>
        <label className="sb-sky-time">Time <input type="range" min={-12} max={12} step={0.25} value={hours} aria-valuetext={`${hours} hours from now`} onChange={(event) => setHours(Number(event.target.value))} /> <span>{hours === 0 ? "Now" : `${hours > 0 ? "+" : ""}${hours} h`}</span></label>
      </div>
      {notice && <p role="status">{notice}</p>}
      <div className="sb-sky-layout">
        <canvas ref={canvas} className="sb-sky-canvas" data-testid="sky-canvas" aria-label="Interactive sky chart. Drag to pan, scroll or pinch to zoom."
          onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} />
        <aside className="sb-sky-side">
          {results.length > 0 && (
            <ul className="sb-sky-results">
              {results.map((row) => (
                <li key={`${row.kind}-${row.name}-${row.ra}`}><button type="button" className="sb-button" onClick={() => void openObject(row)}>{row.name}</button></li>
              ))}
            </ul>
          )}
          {card && (
            <article data-testid="sky-object">
              <h2>{card.name}</h2>
              <p>{card.type || card.kind || "Object"}{card.magnitude != null ? ` · mag ${card.magnitude.toFixed(1)}` : ""}{card.size_arcmin ? ` · ${card.size_arcmin}′` : ""}</p>
              <p>RA {card.ra.toFixed(3)}° · Dec {card.dec.toFixed(3)}°</p>
              <p>{card.altitude_deg == null ? "Altitude needs a saved location." : `Altitude ${card.altitude_deg.toFixed(1)}°`}</p>
              <p>Rise {stamp(card.rise)} · Transit {stamp(card.transit)} · Set {stamp(card.set)}</p>
              <Link className="sb-button sb-primary" href={`/party/create?name=${encodeURIComponent(card.name)}&ra=${card.ra}&dec=${card.dec}`}>Create party on this target</Link>
              <button type="button" className="sb-button" onClick={() => setParties(matches.length ? matches : parties)}>Open parties on this target</button>
              <ul>{(matches.length ? matches : []).map((party) => <li key={party.id}><Link href={`/party/${party.id}`}>{party.name || party.target?.name}</Link></li>)}</ul>
            </article>
          )}
          {(showFrames || showFov) && frameList.length > 0 && (
            <ul className="sb-sky-legend" aria-label="Member frames">
              {frameList.map((frame) => {
                const key = frameKey(frame);
                return (
                  <li key={key}>
                    <label><input type="checkbox" checked={!hidden.includes(key)} onChange={() => setHidden(hidden.includes(key) ? hidden.filter((item) => item !== key) : [...hidden, key])} /> <span style={{ color: colors[key] }}>{frame.name || frame.member}{frame.rig?.name ? ` · ${frame.rig.name}` : ""}</span></label>
                  </li>
                );
              })}
            </ul>
          )}
          <p className="sb-credit">Stars: Yale Bright Star Catalogue. Deep-sky positions: CDS/SIMBAD. Background: DSS2 via CDS HiPS2FITS when the survey loads; otherwise the starfield.</p>
        </aside>
      </div>
    </main>
  );
}

function stamp(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function hitTest(world: World, x: number, y: number, width: number, height: number): { name: string; ra: number; dec: number; kind?: string } | null {
  const when = whenFrom(world.hours);
  if (world.showFrames || world.showFov) {
    let best: SkyFrame | null = null;
    let area = Infinity;
    for (const frame of [...(world.showFov ? world.fovFrames : []), ...(world.showFrames ? world.frames : [])]) {
      if (!frame.corners || world.hidden.has(frameKey(frame))) continue;
      const poly = frame.corners.map(([ra, dec]) => {
        const point = projectObject(world, ra, dec, when, width, height);
        return [point?.x ?? -9999, point?.y ?? -9999] as [number, number];
      });
      if (!insidePolygon([x, y], poly)) continue;
      const size = (frame.width_deg || 1) * (frame.height_deg || 1);
      if (size < area) { best = frame; area = size; }
    }
    if (best?.ra != null && best.dec != null) return { name: best.name || best.member, ra: best.ra, dec: best.dec, kind: "frame" };
  }
  for (const party of world.parties) {
    if (party.target?.ra == null || party.target.dec == null) continue;
    const point = projectObject(world, party.target.ra, party.target.dec, when, width, height);
    if (point && Math.hypot(point.x - x, point.y - y) < 10) return { name: String(party.id), ra: party.target.ra, dec: party.target.dec, kind: "party" };
  }
  let nearest: { name: string; ra: number; dec: number; distance: number } | null = null;
  for (const star of world.stars) {
    if (star.magnitude > 3.5 || !star.name) continue;
    const point = projectObject(world, star.ra, star.dec, when, width, height);
    if (!point) continue;
    const distance = Math.hypot(point.x - x, point.y - y);
    if (distance < 14 && (!nearest || distance < nearest.distance)) nearest = { name: star.name, ra: star.ra, dec: star.dec, distance };
  }
  for (const object of world.deep) {
    const point = projectObject(world, object.ra, object.dec, when, width, height);
    if (!point) continue;
    const distance = Math.hypot(point.x - x, point.y - y);
    if (distance < 16 && (!nearest || distance < nearest.distance)) nearest = { name: object.name, ra: object.ra, dec: object.dec, distance };
  }
  return nearest;
}
