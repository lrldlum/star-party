"use strict";

// Live stack display sliders. Defaults are the Dec 6 acceptance look.
// Demo mode paints a local preview. A real party talks to the display-look API.

const DEFAULTS = {
  stretch: { strength: 1, black_point: 0, midtone: 0.5, saturation: 1.15 },
  gradient: { strength: 1, order: 2, method: "polynomial" },
  colorcal: { strength: 1, fallback: "star-average" },
  deconv: { strength: 0.6, iterations: 6, psf_px: 15 },
  star_reduction: { strength: 0.45 },
  noise: { strength: 0.25 },
  applied_version: 0,
  set_by: null,
  preset: "auto",
};

const SLIDERS = [
  ["stretch", "strength", "Stretch strength", 0, 1, 0.01, (v) => v.toFixed(2)],
  ["stretch", "black_point", "Black point", 0, 0.05, 0.0001, (v) => `${(v * 100).toFixed(2)} %`],
  ["stretch", "midtone", "Midtones · shadows", 0.05, 0.95, 0.01, (v) => v.toFixed(2)],
  ["stretch", "saturation", "Saturation", 0, 2, 0.01, (v) => `${v.toFixed(2)}×`],
  ["gradient", "strength", "Gradient", 0, 1, 0.01, (v) => v.toFixed(2)],
  ["colorcal", "strength", "Colour calibration", 0, 1, 0.01, (v) => v.toFixed(2)],
  ["deconv", "strength", "Deconvolution", 0, 1, 0.01, (v) => v.toFixed(2)],
  ["deconv", "iterations", "Deconv iterations", 1, 12, 1, (v) => String(Math.round(v))],
  ["star_reduction", "strength", "Star reduction", 0, 1, 0.01, (v) => v.toFixed(2)],
  ["noise", "strength", "Noise reduction", 0, 1, 0.01, (v) => v.toFixed(2)],
];

const PRESETS = {
  Auto: null,
  Nebula: { stretch: { saturation: 1.35, midtone: 0.42 }, star_reduction: { strength: 0.55 }, noise: { strength: 0.3 } },
  Galaxy: { stretch: { saturation: 1.05, midtone: 0.55 }, deconv: { strength: 0.45 }, star_reduction: { strength: 0.35 } },
  Narrowband: { stretch: { saturation: 1.45 }, deconv: { strength: 0.75, iterations: 8 }, noise: { strength: 0.35 } },
  Soft: { stretch: { strength: 0.85, saturation: 1.05 }, deconv: { strength: 0.25, iterations: 3 }, star_reduction: { strength: 0.2 }, noise: { strength: 0.15 } },
};

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function chipText(look) {
  const s = look.stretch;
  const d = look.deconv;
  return [
    "Stretch set by host",
    `sat ${s.saturation.toFixed(2)}×`,
    `black ${(s.black_point * 100).toFixed(2)}%`,
    `mid ${s.midtone.toFixed(2)}`,
    `gradient ${look.gradient.strength.toFixed(2)}`,
    `colour ${look.colorcal.strength.toFixed(2)}`,
    `deconv ${d.strength.toFixed(2)}/${Math.round(d.iterations)}`,
    `stars ${look.star_reduction.strength.toFixed(2)}`,
    `noise ${look.noise.strength.toFixed(2)}`,
  ].join(" · ");
}

function readValue(look, group, key) {
  return look[group][key];
}

function writeValue(look, group, key, value, step) {
  const next = clone(look);
  next[group][key] = step >= 1 ? Math.round(value) : Math.round(value * 10000) / 10000;
  next.preset = "custom";
  return next;
}

function mergePreset(base, patch) {
  const next = clone(base);
  if (!patch) return next;
  Object.keys(patch).forEach((group) => {
    next[group] = Object.assign({}, next[group], patch[group]);
  });
  return next;
}

function paintNebula(canvas, look) {
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  const sat = look.stretch.saturation;
  const mid = look.stretch.midtone;
  const black = look.stretch.black_point;
  ctx.clearRect(0, 0, w, h);
  const sky = ctx.createLinearGradient(0, 0, w, h);
  sky.addColorStop(0, "#120814");
  sky.addColorStop(1, "#061018");
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, w, h);
  const glow = ctx.createRadialGradient(w * 0.42, h * 0.48, 10, w * 0.48, h * 0.5, w * 0.42);
  const lift = Math.max(0.2, mid);
  glow.addColorStop(0, `rgba(255, 186, 214, ${Math.min(1, 0.95 * sat * lift)})`);
  glow.addColorStop(0.35, `rgba(92, 120, 255, ${0.55 * sat})`);
  glow.addColorStop(0.7, `rgba(255, 120, 60, ${0.45 * look.gradient.strength})`);
  glow.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, w, h);
  ctx.globalCompositeOperation = "screen";
  for (let i = 0; i < 80; i += 1) {
    const x = (Math.sin(i * 12.9898) * 43758.5453) % 1;
    const y = (Math.sin(i * 78.233) * 12345.678) % 1;
    const px = Math.abs(x) * w;
    const py = Math.abs(y) * h;
    const r = (i % 7 === 0 ? 2.2 : 0.8) * (1.15 - look.star_reduction.strength);
    ctx.fillStyle = `rgba(255,255,255,${0.35 + (i % 5) * 0.1})`;
    ctx.beginPath();
    ctx.arc(px, py, Math.max(0.3, r), 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.globalCompositeOperation = "source-over";
  if (black > 0) {
    ctx.fillStyle = `rgba(0,0,0,${Math.min(0.65, black * 8)})`;
    ctx.fillRect(0, 0, w, h);
  }
}

function histogram(look) {
  const black = look.stretch.black_point / 0.05;
  const mid = (look.stretch.midtone - 0.05) / 0.9;
  const white = 0.985;
  const path = [];
  for (let i = 0; i <= 60; i += 1) {
    const x = i / 60;
    const y = Math.exp(-Math.pow((x - 0.28) / 0.12, 2)) * 0.7 + Math.exp(-Math.pow((x - 0.55) / 0.28, 2)) * 0.28;
    path.push(`${(x * 100).toFixed(2)},${(80 - y * 70).toFixed(2)}`);
  }
  const svg = `<svg viewBox="0 0 100 80" preserveAspectRatio="none" aria-hidden="true">
    <polyline fill="none" stroke="#8ea0b3" stroke-width="1.4" points="${path.join(" ")}"/>
    <line x1="${(black * 100).toFixed(1)}" y1="8" x2="${(black * 100).toFixed(1)}" y2="74" stroke="#F2A65E" stroke-width="1"/>
    <line x1="${(mid * 100).toFixed(1)}" y1="8" x2="${(mid * 100).toFixed(1)}" y2="74" stroke="#F2A65E" stroke-dasharray="2 2" stroke-width="1"/>
    <line x1="${(white * 100).toFixed(1)}" y1="8" x2="${(white * 100).toFixed(1)}" y2="74" stroke="#F2A65E" stroke-width="1"/>
  </svg>`;
  document.getElementById("hist").innerHTML = svg;
}

const state = {
  look: clone(DEFAULTS),
  canEdit: true,
  stackId: null,
  demo: false,
  timer: null,
  generation: 0,
};

function render() {
  const look = state.look;
  document.getElementById("lab-black").textContent = `Black ${(look.stretch.black_point * 100).toFixed(2)} %`;
  document.getElementById("lab-mid").textContent = `Midtone ${look.stretch.midtone.toFixed(2)}`;
  document.getElementById("guest-chip").textContent = chipText(look);
  histogram(look);
  paintNebula(document.getElementById("nebula"), look);
  paintNebula(document.getElementById("nebula-guest"), look);
  document.querySelectorAll("[data-slider]").forEach((input) => {
    const [group, key] = input.dataset.slider.split(".");
    const spec = SLIDERS.find((row) => row[0] === group && row[1] === key);
    const value = readValue(look, group, key);
    if (document.activeElement !== input) input.value = String(value);
    input.style.setProperty("--p", `${((value - spec[3]) / (spec[4] - spec[3])) * 100}%`);
    input.parentElement.querySelector("span").textContent = spec[6](value);
  });
  document.querySelectorAll("#presets button").forEach((button) => {
    button.classList.toggle("on", button.dataset.preset === (look.preset === "custom" ? "" : titlePreset(look.preset)));
  });
  document.body.classList.toggle("guest", !state.canEdit);
  document.getElementById("phone-sub").textContent = state.canEdit
    ? "Host adjusts how the combined stack looks for the whole party."
    : "The host sets the look. This view is read only.";
}

function titlePreset(name) {
  if (!name) return "Auto";
  return name.charAt(0).toUpperCase() + name.slice(1);
}

function mount() {
  const presets = document.getElementById("presets");
  Object.keys(PRESETS).forEach((name) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = name;
    button.dataset.preset = name;
    button.addEventListener("click", () => {
      state.look = mergePreset(DEFAULTS, PRESETS[name]);
      state.look.preset = name.toLowerCase();
      render();
      schedule(false);
    });
    presets.appendChild(button);
  });
  const root = document.getElementById("sliders");
  SLIDERS.forEach((spec) => {
    const wrap = document.createElement("label");
    wrap.className = "slider";
    const row = document.createElement("div");
    row.className = "row";
    const name = document.createElement("b");
    name.textContent = spec[2];
    const value = document.createElement("span");
    row.append(name, value);
    const input = document.createElement("input");
    input.type = "range";
    input.min = String(spec[3]);
    input.max = String(spec[4]);
    input.step = String(spec[5]);
    input.dataset.slider = `${spec[0]}.${spec[1]}`;
    input.addEventListener("input", () => {
      state.look = writeValue(state.look, spec[0], spec[1], Number(input.value), spec[5]);
      render();
      schedule(false);
    });
    wrap.append(row, input);
    root.appendChild(wrap);
  });
  document.getElementById("reset").addEventListener("click", () => resetLook());
  document.getElementById("apply").addEventListener("click", () => schedule(true));
  document.getElementById("night").addEventListener("click", (event) => {
    const on = document.body.classList.toggle("red");
    event.currentTarget.setAttribute("aria-pressed", on ? "true" : "false");
  });
  document.getElementById("pause").addEventListener("click", () => {
    const button = document.getElementById("pause");
    const paused = button.dataset.paused === "1";
    button.dataset.paused = paused ? "0" : "1";
    button.textContent = paused ? "Pause preview" : "Preview paused";
    document.getElementById("age-pill").textContent = paused ? "Preview · updated just now" : "Preview · paused";
  });
}

function schedule(immediate) {
  if (!state.canEdit) return;
  clearTimeout(state.timer);
  const run = () => applyLook();
  if (immediate) run();
  else state.timer = setTimeout(run, 400);
}

async function applyLook() {
  const ticket = ++state.generation;
  const hint = document.getElementById("hint");
  if (state.demo || !state.stackId) {
    hint.textContent = "Preview updated. Apply to party sends this look to everyone.";
    document.getElementById("age-pill").textContent = "Preview · updated just now";
    document.getElementById("applied-pill").textContent = "Host look applied";
    return;
  }
  hint.textContent = "Rendering preview…";
  try {
    const preview = await fetch(`/api/stacks/${state.stackId}/display-look/preview`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(state.look),
    });
    if (ticket === state.generation && preview.ok) {
      const blob = await preview.blob();
      showImage(URL.createObjectURL(blob));
    }
    const saved = await fetch(`/api/stacks/${state.stackId}/display-look`, {
      method: "PUT",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(state.look),
    });
    if (ticket !== state.generation) return;
    if (saved.status === 403) {
      state.canEdit = false;
      hint.textContent = "Only the party host can change the look.";
      render();
      return;
    }
    if (saved.ok) {
      const body = await saved.json();
      if (body.display_look) state.look = body.display_look;
      hint.textContent = "Changes show on your preview at once. Apply to party sends them to everyone's live view.";
      render();
    }
  } catch (err) {
    if (ticket === state.generation) hint.textContent = "The preview will retry on the next change.";
  }
}

async function resetLook() {
  clearTimeout(state.timer);
  if (state.demo || !state.stackId) {
    state.look = clone(DEFAULTS);
    render();
    document.getElementById("hint").textContent = "Reset to the Dec 6 defaults.";
    return;
  }
  const saved = await fetch(`/api/stacks/${state.stackId}/display-look/reset`, { method: "POST", credentials: "include" });
  if (saved.ok) {
    const body = await saved.json();
    state.look = body.display_look || clone(DEFAULTS);
    render();
    document.getElementById("hint").textContent = "Reset to the Dec 6 defaults.";
  }
}

function showImage(url) {
  ["preview", "preview-guest"].forEach((id) => {
    const img = document.getElementById(id);
    img.hidden = false;
    img.src = url;
  });
  document.getElementById("nebula").hidden = true;
  document.getElementById("nebula-guest").hidden = true;
}

async function boot() {
  const params = new URLSearchParams(location.search);
  const party = window.STACK_LOOK_PARTY;
  state.demo = params.get("demo") === "1" || party === "demo";
  state.canEdit = params.get("role") !== "guest";
  mount();
  if (!state.demo && party && party !== "demo") {
    try {
      const room = await fetch(`/api/parties/${party}`, { credentials: "include" }).then((res) => res.ok ? res.json() : null);
      const info = room && (room.party || room);
      if (info) {
        state.canEdit = params.get("role") === "guest" ? false : !!info.is_host;
        const name = info.name || "Party";
        const target = (info.target && info.target.name) || "";
        document.getElementById("desk-sub").textContent = [name, target].filter(Boolean).join(" · ");
        document.getElementById("phone-kicker").textContent = `${name} · LIVE`.toUpperCase();
        if (info.host && info.host.display_name) document.getElementById("host-name").textContent = info.host.display_name;
        const stack = info.stack || {};
        state.stackId = stack.engine_stack_id || null;
        if (stack.display_look) state.look = stack.display_look;
        if (stack.display_preview_url || stack.preview_url) showImage(stack.display_preview_url || stack.preview_url);
      }
    } catch (err) {
      state.demo = true;
    }
  }
  render();
}

boot();
