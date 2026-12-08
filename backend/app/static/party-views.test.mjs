import assert from "node:assert/strict";
import test from "node:test";
import {mountPartyViews} from "./party-views.mjs";

function element() {
  const attributes = new Map();
  return {
    classList: {toggle() {}},
    setAttribute: (key, value) => attributes.set(key, value),
    getAttribute: (key) => attributes.get(key),
    removeAttribute: (key) => attributes.delete(key),
    set src(value) { attributes.set("src", value); },
    get src() { return attributes.get("src"); },
    replaceChildren(...children) { this.options = children; },
    addEventListener() {},
  };
}

function setup(request) {
  const buttons = Object.fromEntries(["global", "personal", "coverage"].map((view) => [
    view, {...element(), dataset: {view}},
  ]));
  const nodes = Object.fromEntries([
    "party-views", "personal-master", "after", "before", "before-clip", "slider", "view-status",
  ].map((id) => [id, element()]));
  nodes["party-views"].querySelectorAll = () => Object.values(buttons);
  const controller = mountPartyViews({getElementById: (id) => nodes[id], createElement: element}, request);
  return {controller, nodes, buttons};
}

const stack = {engine_stack_id: "abcdef", stack_version: 4, preview_url: "/preview?v=3&t=token", before_url: "/before"};
const first = {rig: "rig 1", filter: "l-extreme", channel: "color"};
const second = {rig: "rig 2", filter: "uv/ir cut", channel: "color"};
const catalog = (data) => ({ok: true, json: async () => data});

test("Global, Personal and Coverage switch images, selection, and comparison controls", async () => {
  const requests = [];
  const {controller, nodes, buttons} = setup(async (url) => {
    requests.push(url);
    return catalog({fallback: false, masters: [first, second]});
  });
  const image = nodes.after;
  const picker = nodes["personal-master"];
  await controller.update(stack, true);
  assert.equal(image.src, stack.preview_url);
  assert.equal(buttons.global.getAttribute("aria-pressed"), "true");
  assert.equal(nodes.slider.hidden, false);

  await buttons.personal.onclick();
  assert.deepEqual(requests, ["/api/stacks/abcdef/views/personal?v=4"]);
  assert.equal(buttons.global.getAttribute("aria-pressed"), "false");
  assert.equal(buttons.personal.getAttribute("aria-pressed"), "true");
  assert.equal(picker.hidden, false);
  assert.equal(nodes.slider.hidden, true);
  assert.match(image.src, /\/personal\?format=png&v=4&rig=rig\+1/);
  picker.value = picker.options[1].value;
  picker.onchange();
  assert.match(image.src, /rig=rig\+2&filter=uv%2Fir\+cut/);
  await controller.update({...stack, stack_version: 5}, true);
  assert.match(image.src, /v=5&rig=rig\+2/);

  await buttons.coverage.onclick();
  assert.equal(buttons.coverage.getAttribute("aria-pressed"), "true");
  assert.equal(picker.hidden, true);
  assert.equal(image.src, "/api/stacks/abcdef/views/coverage?v=5");
  await buttons.global.onclick();
  assert.equal(image.src, stack.preview_url);
  assert.equal(nodes.slider.hidden, false);
});

test("fallback displays the current stack and leaving clears the private view", async () => {
  const {controller, nodes, buttons} = setup(async () => catalog({fallback: true, masters: []}));
  await controller.update(stack, true);
  await buttons.personal.onclick();
  assert.match(nodes.after.src, /\/personal\?format=png&v=4/);
  assert.equal(nodes["personal-master"].hidden, true);
  await controller.update(stack, false);
  assert.equal(nodes["party-views"].hidden, true);
  assert.equal(nodes.after.src, stack.preview_url);
});

test("a pending personal catalog cannot replace the Coverage view", async () => {
  let resolve;
  const {controller, nodes, buttons} = setup(() => new Promise((done) => { resolve = done; }));
  await controller.update(stack, true);
  const pending = buttons.personal.onclick();
  await buttons.coverage.onclick();
  resolve(catalog({fallback: false, masters: [first]}));
  await pending;
  assert.equal(nodes.after.src, "/api/stacks/abcdef/views/coverage?v=4");
  assert.equal(nodes["personal-master"].hidden, true);
});
