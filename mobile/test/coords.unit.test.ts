import { test } from "node:test";
import assert from "node:assert/strict";
import { parseDec, parseRa, parseRaDec } from "../src/coords";

const near = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-4, `${a} vs ${b}`);

test("RA: sexagesimal hours and decimal degrees", () => {
  for (const s of ["05h35m17.3s", "5:35:17.3", "05 35 17.3", "5h 35m 17.3s"]) near((parseRa(s) as any).deg, 83.822083);
  near((parseRa("83.82") as any).deg, 83.82);
  near((parseRa("5.5h") as any).deg, 82.5);
  assert.match((parseRa("25:00:00") as any).error, /under 24/);
  assert.match((parseRa("05:61:00") as any).error, /under 60/);
  assert.match((parseRa("361") as any).error, /under 360/);
  assert.match((parseRa("-5") as any).error, /negative/);
  assert.match((parseRa("M42") as any).error, /not an RA/);
});

test("Dec: sexagesimal and decimal, signs and unicode", () => {
  for (const s of ["-05°23'28\"", "-05:23:28", "-5 23 28", "-5d23m28s", "−05°23′28″"]) near((parseDec(s) as any).deg, -5.391111);
  near((parseDec("+41:16:09") as any).deg, 41.269167);
  near((parseDec("-5.39") as any).deg, -5.39);
  assert.match((parseDec("91") as any).error, /between -90 and \+90/);
  assert.match((parseDec("10:60:00") as any).error, /under 60/);
  assert.deepEqual(parseRaDec("05:35:17.3", "-05:23:28"), { ra: 83.822083, dec: -5.391111 });
});
