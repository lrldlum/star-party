import test from "node:test";
import assert from "node:assert/strict";
import {recipe, payload} from "./presets.js";

test("Auto delegates selection to the server", () => assert.deepEqual(recipe("Auto"), {path:"auto",body:{}}));
for (const [name, targets] of [["HaRGB", ["R"]], ["Ha into L", ["L"]], ["Ha into R + L", ["R","L"]]]) {
  test(name, () => {
    const {path, body} = recipe(name);
    assert.equal(path, "blend");
    const steps = [body, body.second].filter(Boolean);
    assert.deepEqual(steps.map(s => s.target), targets);
    assert.ok(steps.every(s => s.source === "Ha" && s.strength === 0.5 && s.mode === "screen"));
    body.strength = 0;
    assert.equal(recipe(name).body.strength, 0.5);
  });
}
for (const name of ["HOO","SHO"]) test(name, () => {
  const {path,body} = recipe(name);
  assert.equal(path, "palette");
  assert.equal(body.name, name);
});
for (const name of ["RGB", "LRGB"]) test(name, () => {
  const {path,body} = recipe(name);
  assert.equal(path, "combine");
  assert.equal(body.luminance, name === "LRGB");
  assert.deepEqual(body.weights, [1,1,1]);
});

test("HOO scales the full slider range to the engine limit without compounding", () => {
  const config = recipe("HOO");
  config.body.ha_in_green = 1;
  assert.deepEqual(payload(config, "personal"), {name:"HOO", scope:"personal", ha_in_green:0.6});
  assert.equal(payload(config, "group").ha_in_green, 0.6);
});

test("an adjusted pair stays in one group request", () => {
  const config = recipe("Ha into R + L");
  config.body.second = {source:"OIII", target:"G", strength:0, mode:"screen"};
  assert.deepEqual(payload(config, "group"), {
    scope:"group", source:"Ha", target:"R", strength:0.5, mode:"screen",
    second:{source:"OIII", target:"G", strength:0, mode:"screen"}
  });
});
