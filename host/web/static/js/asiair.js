import { putJson } from "./api.js";
import { byId, clear, setMeter, show } from "./dom.js";
import { formatAgo, formatBytes, pulledCount, viaWords } from "./format.js";

const BADGE = {
  idle: "Idle",
  searching: "Searching",
  connected: "Connected",
  reconnecting: "Reconnecting",
  error: "Error",
};

let lastAnnounced = "";

export function renderAsiair(asiair, ingest, stacked, nowMs) {
  const state = BADGE[asiair.state] ? asiair.state : "idle";
  const badge = byId("asiair-badge");
  badge.className = `badge badge-${state}`;
  badge.textContent = BADGE[state];
  if (badge.textContent !== lastAnnounced) {
    lastAnnounced = badge.textContent;
    byId("live").textContent = `ASIAIR ${badge.textContent}`;
  }

  byId("asiair-address").textContent = asiair.address ? String(asiair.address) : "none";
  byId("asiair-via").textContent = viaWords(asiair.via);
  byId("asiair-share").textContent = asiair.share ? String(asiair.share) : "none";
  const cal = Number(asiair.frames_skipped_calibration) || 0;
  const dup = Number(asiair.frames_skipped_duplicate) || 0;
  const skipped = byId("asiair-skipped");
  if (cal || dup) {
    const dupWord = dup === 1 ? "duplicate" : "duplicates";
    skipped.textContent = `Skipped ${cal} calibration, ${dup} ${dupWord}.`;
    show(skipped, true);
  } else {
    skipped.textContent = "";
    show(skipped, false);
  }

  const counted = pulledCount(asiair.frames_pulled, ingest.frames_recovered);
  const pulledLabel = byId("frames-pulled-label");
  if (pulledLabel) pulledLabel.textContent = counted.label;
  byId("frames-pulled").textContent = counted.value;
  byId("frames-uploaded").textContent = String(Number(ingest.frames_uploaded) || 0);
  byId("frames-stacked").textContent = String(Number(stacked) || 0);

  const epoch = asiair.last_frame_at == null ? ingest.last_frame_at : asiair.last_frame_at;
  const last = byId("last-frame");
  if (epoch == null) {
    delete last.dataset.epoch;
    last.textContent = "no frames yet";
  } else {
    last.dataset.epoch = String(epoch);
    last.textContent = formatAgo(Number(epoch), nowMs);
  }

  const fileName = asiair.current_file ? String(asiair.current_file) : "";
  const total = Number(asiair.current_total) || 0;
  const got = Number(asiair.current_bytes) || 0;
  const file = byId("current-file");
  if (!fileName) {
    file.textContent = "No file in progress";
    setMeter(byId("file-meter"), 0);
  } else if (total > 0) {
    file.textContent = `${fileName} · ${formatBytes(got)} of ${formatBytes(total)}`;
    setMeter(byId("file-meter"), Math.round((got / total) * 100));
  } else {
    file.textContent = fileName;
    setMeter(byId("file-meter"), 0);
  }

  const retry = byId("reconnect-line");
  if (asiair.next_retry_in_s == null) {
    delete retry.dataset.deadline;
    delete retry.dataset.attempt;
    retry.textContent = "";
    show(retry, false);
  } else {
    retry.dataset.deadline = String(nowMs + Number(asiair.next_retry_in_s) * 1000);
    retry.dataset.attempt = String(Number(asiair.reconnect_attempt) || 0);
    show(retry, true);
    paintCountdown(retry, nowMs);
  }

  const paused = byId("asiair-paused");
  if (asiair.paused_reason === "disk_full" || ingest.paused_reason === "disk_full") {
    paused.textContent = "Paused: the disk is full. Nothing is being pulled.";
    show(paused, true);
  } else if (asiair.paused_reason) {
    paused.textContent = `Paused: ${asiair.paused_reason}`;
    show(paused, true);
  } else {
    paused.textContent = "";
    show(paused, false);
  }

  const statusError = byId("asiair-error");
  let serverError = asiair.last_error || ingest.last_error || "";
  if ((asiair.paused_reason === "disk_full" || ingest.paused_reason === "disk_full") && /still being saved/i.test(String(serverError))) {
    serverError = "";
  }
  statusError.textContent = serverError ? String(serverError) : "";
  show(statusError, Boolean(serverError));

  renderSteps(Array.isArray(asiair.steps) ? asiair.steps : []);
  renderImport(asiair);
  const connected = state === "searching" || state === "connected" || state === "reconnecting" || state === "error";
  const disconnect = byId("disconnect");
  disconnect.textContent = state === "searching" ? "Stop" : "Disconnect";
  show(disconnect, connected);
  const connect = byId("connect");
  const pullingOff = asiair.pulling_enabled === false;
  show(connect, state !== "connected");
  connect.disabled = pullingOff;
  const quiet = pullingOff || (state !== "idle" && state !== "error");
  connect.className = quiet ? "secondary" : "primary";
  const off = byId("asiair-off");
  if (off) {
    off.textContent = pullingOff
      ? "ASIAIR pulling is turned off on this computer. Turn it on, then connect."
      : "";
    show(off, pullingOff);
  }
  if (state === "searching") {
    if (!badge.dataset.since) badge.dataset.since = String(nowMs);
    const elapsed = Math.max(0, Math.round((nowMs - Number(badge.dataset.since)) / 1000));
    badge.textContent = `◌ Searching… ${elapsed} s`;
    if (elapsed >= 60) {
      statusError.textContent = "Still searching after 60 s. Check the discovery steps, or type the ASIAIR address.";
      show(statusError, true);
      show(byId("discovery"), true);
    }
  } else {
    delete badge.dataset.since;
    if (state === "connected") badge.textContent = "● Connected";
    if (state === "error") badge.textContent = "▲ Error";
  }
  const waiting = Number(ingest.queue) || 0;
  if (waiting > 0) {
    const noun = waiting === 1 ? "1 frame is" : `${waiting} frames are`;
    const why = ingest.last_error ? ` ${ingest.last_error}` : "";
    statusError.textContent = `${noun} waiting to be stacked.${why}`;
    show(statusError, true);
  }
}

let choosing = false;

function renderImport(asiair) {
  const box = byId("asiair-import");
  const drives = Array.isArray(asiair.drives) ? asiair.drives : [];
  const folders = Array.isArray(asiair.folders) ? asiair.folders : [];
  const folder = asiair.folder ? String(asiair.folder) : "";
  const showBox = drives.length > 0 || folders.length > 0 || Boolean(folder);
  show(box, showBox);
  const choices = byId("asiair-drive-choices");
  clear(choices);
  show(byId("asiair-drive-label"), drives.length > 0);
  drives.forEach((drive) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = drive.id === asiair.drive ? "on" : "";
    button.textContent = drive.label ? String(drive.label) : String(drive.id || "");
    button.addEventListener("click", () => chooseImport({ drive: drive.id }));
    choices.append(button);
  });
  const line = byId("asiair-folder-line");
  if (folder && folders.length === 0) {
    line.textContent = `Folder: ${folder}. Frames from before this party started stay on the ASIAIR.`;
    show(line, true);
  } else if (drives.length && !folders.length) {
    line.textContent = "Frames from before this party started stay on the ASIAIR.";
    show(line, true);
  } else {
    line.textContent = "";
    show(line, false);
  }
  const block = byId("asiair-folder-block");
  const folderChoices = byId("asiair-folder-choices");
  clear(folderChoices);
  show(block, folders.length > 0);
  const target = asiair.target ? String(asiair.target) : "tonight's target";
  byId("asiair-folder-label").textContent = `No folder matches ${target}. Which folder should be used?`;
  folders.forEach((name) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = String(name);
    button.addEventListener("click", () => chooseImport({ folder: name }));
    folderChoices.append(button);
  });
}

async function chooseImport(patch) {
  if (choosing) return;
  choosing = true;
  const formError = byId("asiair-form-error");
  try {
    await putJson("/host/api/asiair", patch);
    formError.textContent = "";
  } catch (err) {
    formError.textContent = err.message;
  } finally {
    choosing = false;
  }
}

function renderSteps(steps) {
  const list = byId("discovery-steps");
  clear(list);
  steps.forEach((step) => {
    const item = document.createElement("li");
    const method = step && step.method ? String(step.method) : "step";
    const host = step && step.host ? String(step.host) : "";
    const mark = step && step.ok ? "OK" : "Not found";
    const detail = step && step.detail ? String(step.detail) : "";
    item.textContent = [method, host, mark, detail].filter(Boolean).join(" · ");
    list.append(item);
  });
  show(byId("discovery"), steps.length > 0);
}

function paintCountdown(line, nowMs) {
  const left = Math.max(0, Math.ceil((Number(line.dataset.deadline) - nowMs) / 1000));
  const attempt = line.dataset.attempt || "0";
  line.textContent = `Reconnect attempt ${attempt}. Next try in ${left} s.`;
}

export function tickAsiair(nowMs) {
  const last = byId("last-frame");
  if (last.dataset.epoch) {
    last.textContent = formatAgo(Number(last.dataset.epoch), nowMs);
  }
  const retry = byId("reconnect-line");
  if (retry.dataset.deadline) {
    paintCountdown(retry, nowMs);
  }
}

export function resetAsiairAnnouncement() {
  lastAnnounced = "";
}
