import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { JSDOM } from "jsdom";
import {
  BUSY_ATTEMPTS,
  BUSY_PROMPT,
  busyStatus,
  connectUntilReady,
  equipmentMessage,
  progressLabel,
  pullerDetail,
  pullerLabel,
  pullerUpdate,
} from "../src/asiair/windowsEquipment";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("reconnecting status names the countdown, the file and the bytes", () => {
  const label = pullerLabel({ state: "reconnecting", next_retry_in_s: 12.2, puller: "reconnecting" });
  assert.equal(label.label, "Reconnecting in 13 s");
  assert.equal(pullerLabel({ state: "reconnecting", next_retry_in_s: null }).label, "Reconnecting…");
  assert.match(equipmentMessage("not_found"), /same network/);
  assert.equal(label.online, false);
  assert.equal(pullerLabel({ state: "connected" }).label, "Connected");
  assert.equal(pullerLabel({ state: "searching" }).label, "Searching for ASIAIR…");
  assert.equal(
    pullerDetail({ frames_pulled: 2, current_file: "Light_0004.fit", current_bytes: 2_097_152, current_total: 52_000_000 }),
    "2 frames pulled · Light_0004.fit · 2.0 MB of 49.6 MB",
  );
  assert.match(equipmentMessage("not_found"), /No ASIAIR answered/);
  assert.equal(progressLabel("Searching…", 0), "Searching…");
  assert.equal(progressLabel("Connecting…", 4.8), "Connecting… 4s");
});

test("a stuck puller is retried a few times, then the screen asks to try again", async () => {
  const dom = new JSDOM(`<!doctype html><body><main id="screen"></main></body>`);
  const document = dom.window.document;
  const root = document.getElementById("screen")!;
  const seen: string[] = [];
  const posts: string[] = [];

  function paint(progress: string, message: string, pill: string) {
    root.replaceChildren();
    const status = document.createElement("span");
    status.setAttribute("data-testid", "equipment-status");
    status.textContent = pill;
    const line = document.createElement("p");
    line.setAttribute("data-testid", "equipment-progress");
    line.textContent = progress;
    const note = document.createElement("p");
    note.setAttribute("data-testid", "equipment-message");
    note.textContent = message;
    const connect = document.createElement("button");
    connect.setAttribute("data-testid", "equipment-connect");
    connect.textContent = "Connect";
    const cancel = document.createElement("button");
    cancel.setAttribute("data-testid", "equipment-cancel");
    cancel.textContent = "Cancel";
    root.append(status, line, note, connect, cancel);
  }

  async function connect(address: string) {
    paint("Connecting…", "", "Disconnected");
    const result = await connectUntilReady(
      async (value) => {
        posts.push(value);
        return { host: value, puller: "busy" };
      },
      address,
      {
        cancelled: () => false,
        onStatus: (text) => {
          seen.push(text);
          paint(text, "", "Busy");
        },
      },
    );
    if (result.busyExhausted) paint("", BUSY_PROMPT, "Busy");
    else if (result.host) paint("", `Connected to ${result.host}.`, "Connected");
  }

  paint("", "", "Disconnected");
  await connect("192.0.2.40");
  assert.deepEqual(posts, Array(BUSY_ATTEMPTS).fill("192.0.2.40"));
  assert.deepEqual(seen, [busyStatus(2), busyStatus(3)]);
  assert.equal(root.querySelector('[data-testid="equipment-status"]')!.textContent, "Busy");
  assert.equal(root.querySelector('[data-testid="equipment-message"]')!.textContent, BUSY_PROMPT);
  assert.match(BUSY_PROMPT, /Try again/);
  assert.equal(root.querySelector('[data-testid="equipment-progress"]')!.textContent, "");
});

test("a later try that starts the puller connects without asking again", async () => {
  const answers = ["busy", "started"];
  const seen: string[] = [];
  const result = await connectUntilReady(
    async (address) => ({ host: address, puller: answers.shift() }),
    "198.51.100.8",
    { cancelled: () => false, onStatus: (text) => seen.push(text) },
  );
  assert.equal(result.puller, "started");
  assert.equal(result.host, "198.51.100.8");
  assert.equal(result.busyExhausted, undefined);
  assert.deepEqual(seen, [busyStatus(2)]);
});

test("cancel stops the retries", async () => {
  let posts = 0;
  const result = await connectUntilReady(
    async () => {
      posts += 1;
      return { host: "192.0.2.41", puller: "busy" };
    },
    "192.0.2.41",
    { cancelled: () => posts >= 1, onStatus: () => {} },
  );
  assert.equal(result.cancelled, true);
  assert.equal(posts, 1);
});

test("Find leaves the badge on the puller's real state", async () => {
  const { badgeAfterFind } = await import("../src/asiair/windowsEquipment");
  const dom = new JSDOM("<!doctype html><body><span data-testid='equipment-status'>Checking…</span></body>");
  const pill = dom.window.document.querySelector("[data-testid=equipment-status]")!;
  const puller = { state: "connected", host: "192.0.2.10", frames_pulled: 4 };
  const label = badgeAfterFind(puller);
  pill.textContent = label.label;
  assert.equal(pill.textContent, "Connected");
  assert.equal(label.online, true);
  // A Find that finds nothing must not flip a connected puller to Disconnected.
  assert.equal(badgeAfterFind(puller).label, "Connected");
  assert.equal(badgeAfterFind({ state: "reconnecting", next_retry_in_s: 4 }).label, "Reconnecting in 4 s");
});

test("the v5 screen is native and the injected panel is gone", () => {
  const screen = fs.readFileSync(path.join(HERE, "../src/asiair/WindowsEquipment.tsx"), "utf8");
  const route = fs.readFileSync(path.join(HERE, "../app/asiair/index.tsx"), "utf8");
  const preload = fs.readFileSync(path.join(HERE, "../../packaging/windows/desktop/preload.js"), "utf8");
  assert.match(screen, /My Equipment/);
  assert.match(screen, /Find ASIAIR/);
  assert.match(screen, /Searching for ASIAIR…/);
  assert.match(screen, /equipment-advanced/);
  assert.match(screen, /equipment-address/);
  assert.match(screen, /equipment-cancel/);
  assert.match(screen, /BUSY_PROMPT/);
  assert.match(screen, /equipment-status/);
  assert.equal(/onKeyDown|accessKey|keydown/.test(screen), false);
  assert.match(route, /WindowsEquipment/);
  assert.match(route, /UploadWizard/);
  assert.match(route, /isDesktopHostShell\(\) && !party/);
  assert.equal(preload.includes("windows-equipment.js"), false);
});

test("polling shows local errors separately from the discovery result", () => {
  const result = { message: equipmentMessage("not_found") };
  const searching = { ...result, ...pullerUpdate({ state: "reconnecting", next_retry_in_s: 4 }) };
  assert.equal(searching.pill, "Reconnecting in 4 s");
  assert.match(searching.message, /^No ASIAIR answered/);
  const error = "Local file error at Light.fit: disk full";
  const next = { ...searching, ...pullerUpdate({ state: "connected", local_error: error }) };
  assert.equal(next.detail, error);
  assert.equal(next.message, result.message);
  assert.equal(pullerUpdate({ state: "connected" }).detail, "");
});
