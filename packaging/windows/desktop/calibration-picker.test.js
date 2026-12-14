const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const { bindCalibrationPicker } = require("./calibration-picker");

test("picker rejects foreign frames and arbitrary paths as read handles", async () => {
  const handlers = {};
  const webContents = new EventEmitter();
  const origin = "https://host.invalid";
  bindCalibrationPicker({ removeHandler() {}, handle(k, f) { handlers[k] = f; } }, {}, { webContents }, origin);
  const event = { sender: webContents, senderFrame: { parent: null, url: origin + ".example/" } };
  assert.equal((await handlers["sp-calibration-choose"](event, false)).status, 422);
  event.senderFrame.url = origin + "/";
  assert.equal((await handlers["sp-calibration-read"](event, "../private.fit", 0)).status, 422);
  assert.equal((await handlers["sp-calibration-read"]({ ...event, sender: {} }, "unknown", 0)).status, 422);
});
