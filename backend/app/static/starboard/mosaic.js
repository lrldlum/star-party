const byId = (id) => document.getElementById(id);
const query = new URLSearchParams(location.search);
const party = query.get("party");
const profile = (query.get("profile") ?? sessionStorage.getItem("sp_active_profile") ?? "")
  .trim().replace(/[^a-zA-Z0-9_-]/g, "").slice(0, 32);
const token = localStorage.getItem(profile ? `sp_${profile}_st_token` : "st_token");
const base = `/api/parties/${party}/mosaic`;
const form = byId("grid-form");
let state;
let selected;
let busy = false;

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

function showNight(night) {
  document.documentElement.classList.toggle("night", night);
  byId("night").setAttribute("aria-pressed", String(night));
}
showNight(localStorage.getItem("sp-night") === "1");
byId("night").onclick = () => {
  const night = !document.documentElement.classList.contains("night");
  localStorage.setItem("sp-night", night ? "1" : "0");
  showNight(night);
};

async function request(path = "", body) {
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(base + path, {
    headers, credentials: profile ? "omit" : "same-origin",
    method: body === undefined ? "GET" : "PUT", body: JSON.stringify(body),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "Could not load or save the mosaic plan.");
  }
  return response;
}

async function update(path, body) {
  if (busy) return;
  busy = true;
  try {
    state = await (await request(path, body)).json();
    render();
    byId("status").textContent = "";
  } catch (error) {
    byId("status").textContent = error.message;
  } finally {
    busy = false;
  }
}

function coords(ra, dec) {
  return `${ra.toFixed(4)}°, ${dec >= 0 ? "+" : ""}${dec.toFixed(4)}°`;
}

function names(panel) {
  return panel.assigned.map((id) => state.members.find((member) => member.id === id)?.name).filter(Boolean);
}

function coverage(panel) {
  return Object.entries(panel.coverage).map(([filter, {subs, seconds}]) => {
    const time = seconds >= 3600 ? `${(seconds / 3600).toFixed(1)} h` :
      seconds >= 60 ? `${(seconds / 60).toFixed(1)} min` : `${seconds} s`;
    return `${filter} · ${subs} ${subs === 1 ? "sub" : "subs"} · ${time}`;
  });
}

function select(panel, focus = false) {
  selected = panel.panel_id;
  byId("panel-title").textContent = `Panel ${selected}`;
  const info = byId("panel-info");
  info.replaceChildren(element("p", coords(panel.ra, panel.dec)),
    element("p", names(panel).join(", ") || "Open to claim"));
  if (state.can_edit) {
    const assignment = element("form");
    for (const member of state.members) {
      const label = element("label", member.name);
      label.className = "check";
      const checkbox = element("input");
      checkbox.type = "checkbox";
      checkbox.name = "member";
      checkbox.value = member.id;
      checkbox.checked = panel.assigned.includes(member.id);
      label.prepend(checkbox);
      assignment.append(label);
    }
    const save = element("button", "Save assignment");
    save.type = "submit";
    assignment.append(save);
    assignment.onsubmit = (event) => {
      event.preventDefault();
      const user_ids = new FormData(assignment).getAll("member").map(Number);
      update(`/panels/${selected}/assignment`, { user_ids });
    };
    info.append(assignment);
  } else if (state.can_claim && !panel.assigned.length) {
    const claim = element("button", "Claim this panel");
    claim.onclick = () => update(`/panels/${selected}/assignment`, {});
    info.append(claim);
  }
  for (const button of byId("footprints").children) {
    button.setAttribute("aria-pressed", String(button.dataset.panel === selected));
  }
  if (focus) byId("panel-title").focus();
}

function drawField() {
  if (!state?.enabled) return;
  const {columns, rows, overlap_pct, rotation, width, height} = state;
  const step = 1 - overlap_pct / 100;
  const field = byId("sky");
  const angle = -rotation * Math.PI / 180;
  const c = Math.cos(angle), s = Math.sin(angle);
  const spanX = width * (1 + (columns - 1) * step);
  const spanY = height * (1 + (rows - 1) * step);
  const scale = .82 * Math.min(field.clientWidth / (Math.abs(c) * spanX + Math.abs(s) * spanY),
    field.clientHeight / (Math.abs(s) * spanX + Math.abs(c) * spanY));
  for (const panel of state.panels) {
    const col = Number(panel.panel_id.slice(1)) - 1, row = panel.panel_id.charCodeAt(0) - 65;
    const x = -((col - (columns - 1) / 2) * step * width * scale);
    const y = (row - (rows - 1) / 2) * step * height * scale;
    const button = byId(`field-${panel.panel_id}`);
    button.style.left = `calc(50% + ${x * c - y * s}px)`;
    button.style.top = `calc(50% + ${x * s + y * c}px)`;
    button.style.width = `${width * scale}px`;
    button.style.height = `${height * scale}px`;
    button.style.setProperty("--angle", `${-rotation}deg`);
  }
}
new ResizeObserver(drawField).observe(byId("sky"));

function render() {
  byId("planner").hidden = false;
  byId("target").textContent = state.target ?
    `${state.target.name} · Target center ${coords(state.target.ra, state.target.dec)}` : "Waiting for the party to choose a target.";
  byId("grid-settings").hidden = !state.can_edit;
  byId("coverage").hidden = !state.enabled;
  byId("panel-details").hidden = !state.enabled;
  byId("field-size").textContent = state.enabled ?
    `${state.rows} × ${state.columns} · ${state.overlap_pct}% overlap` : "";
  for (const name of ["rows", "columns", "overlap_pct", "rotation"]) {
    form.elements[name].value = state[name] ?? form.elements[name].defaultValue;
  }
  form.elements.enabled.checked = state.enabled;
  const rig = form.elements.rig_id;
  rig.replaceChildren(new Option("Host’s active rig", ""),
    ...state.rigs.map(({id, name}) => new Option(name, id)));
  if (state.rig_id && state.rigs.some(({id}) => id === state.rig_id)) {
    rig.value = String(state.rig_id);
  } else if (state.frozen && state.rig_name) {
    rig.replaceChildren(new Option(state.rig_name, ""));
  }
  for (const control of form.elements) control.disabled = !!state.frozen;
  byId("grid-note").textContent = state.frozen ? "The grid is locked while imaging." :
    "Changing the grid clears panel assignments.";
  const field = byId("sky");
  field.classList.toggle("empty", !state.enabled);
  field.querySelector("p")?.remove();
  const footprints = byId("footprints");
  const rows = byId("panel-rows");
  footprints.replaceChildren();
  rows.replaceChildren();
  if (!state.enabled) {
    field.append(element("p", state.can_edit ? "Turn on Mosaic to plan the target field." : "Mosaic is off for this party."));
    return;
  }
  for (const panel of state.panels) {
    const stats = coverage(panel);
    const button = element("button");
    button.id = `field-${panel.panel_id}`;
    button.type = "button";
    button.className = "footprint";
    button.dataset.panel = panel.panel_id;
    button.toggleAttribute("data-data", stats.length > 0);
    button.setAttribute("aria-label", `Panel ${panel.panel_id}`);
    button.append(element("span", panel.panel_id));
    button.onclick = () => select(panel);
    footprints.append(button);
    const row = element("tr");
    const cell = element("td");
    const open = element("button", panel.panel_id);
    open.type = "button";
    open.onclick = () => select(panel, true);
    cell.append(open);
    row.append(cell, element("td", coords(panel.ra, panel.dec)), element("td", names(panel).join(", ") || "Open"));
    const progress = element("td");
    progress.append(...(stats.length ? stats : ["Waiting for data"]).map((line) => element("div", line)));
    row.append(progress);
    rows.append(row);
  }
  select(state.panels.find((p) => p.panel_id === selected) || state.panels[0]);
  drawField();
  for (const button of document.querySelectorAll("[data-master]")) button.disabled = !state.stack_id || !state.can_download;
}

form.onsubmit = (event) => {
  event.preventDefault();
  const data = new FormData(form);
  const body = Object.fromEntries(["rows", "columns", "overlap_pct", "rotation"].map((key) => [key, Number(data.get(key))]));
  body.enabled = form.elements.enabled.checked;
  body.rig_id = Number(data.get("rig_id")) || null;
  update("", body);
};
byId("refresh").onclick = () => update("");
for (const button of document.querySelectorAll("[data-file]")) {
  button.onclick = async () => {
    try {
      const file = button.dataset.file;
      const params = file === "coverage.png" && document.documentElement.classList.contains("night") ? "?night=true" : "";
      const blob = await (await request("/" + file + params)).blob();
      const url = URL.createObjectURL(blob);
      const link = element("a");
      link.href = url;
      link.download = file.startsWith("download/") ? "mosaic." + file.split("/")[1] : "mosaic-coverage.png";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      byId("status").textContent = error.message;
    }
  };
}
if (/^\d+$/.test(party ?? "")) {
  byId("back").textContent = "← Back to party";
  byId("back").href = `/party/${party}` + (profile ? `?profile=${encodeURIComponent(profile)}` : "");
  update("");
} else {
  byId("status").textContent = "Open the planner from a party room.";
}
