"use strict";

// A live Star Party stacking session must never be interrupted by a silent install.

const LIVE_STATUSES = new Set(["live", "open"]);

function jobIsActive(job) {
  if (!job || typeof job !== "object") return false;
  const state = String(job.state || job.phase || "").toLowerCase();
  if (state === "running" || state === "queued" || state === "upload" || state === "debounced") return true;
  if (Number(job.in_flight) > 0 || Number(job.pending) > 0) return true;
  return job.kind === "ingest" || job.kind === "restack" || job.kind === "calibration";
}

function stackingSessionActive(snapshot) {
  const snap = snapshot || {};
  if (snap.forceIdle) return false;
  if (snap.heavyBusy) return true;
  if (snap.ingestBusy) return true;
  const jobs = Array.isArray(snap.jobs) ? snap.jobs : (snap.jobs && snap.jobs.jobs) || [];
  if (jobs.some(jobIsActive)) return true;
  const party = snap.party && snap.party.party ? snap.party.party : snap.party;
  if (!party || typeof party !== "object") return false;
  const status = String(party.status || party.state || "").toLowerCase();
  if (LIVE_STATUSES.has(status)) return true;
  if (Number(party.rigs_shooting) > 0) return true;
  const stack = party.stack || {};
  if (String(stack.status || "").toLowerCase() === "stacking") return true;
  return false;
}

function shouldDeferInstall({ autoInstall, sessionActive, userRequested }) {
  if (sessionActive) return true;
  if (userRequested) return false;
  return !autoInstall;
}

module.exports = { stackingSessionActive, shouldDeferInstall, jobIsActive, LIVE_STATUSES };
