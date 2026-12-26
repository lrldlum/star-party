import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  formatObservingLocation,
  locationSectionState,
  observingLocationFromUser,
  radiusSliderState,
} from "../src/createPartyLocation";

const choices = [0, 25, 50, 100, 250, 500] as const;
const saved = observingLocationFromUser({ latitude: 12.25, longitude: -42.5 });

test("saved observing location keeps coordinates and an optional place label", () => {
  assert.deepEqual(saved, { latitude: 12.25, longitude: -42.5, label: null });
  assert.equal(formatObservingLocation(saved!), "12.2500° N, 42.5000° W");
  const named = observingLocationFromUser({
    latitude: "12.25",
    longitude: "-42.5",
    location_label: "  Club dark site  ",
  });
  assert.equal(formatObservingLocation(named!), "Club dark site (12.2500° N, 42.5000° W)");
  assert.equal(observingLocationFromUser({ latitude: 12.25, longitude: null }), null);
  assert.equal(observingLocationFromUser({ latitude: 0, longitude: 0 })?.latitude, 0);
});

test("location section shows the saved site, a missing-location prompt, and error/retry", () => {
  assert.deepEqual(locationSectionState({ data: { location: saved } }), {
    kind: "saved",
    heading: "Saved observing location",
    detail: "12.2500° N, 42.5000° W",
    changeLabel: "Change observing location",
  });
  assert.deepEqual(locationSectionState({ data: { location: null } }), {
    kind: "missing",
    heading: "No observing location saved",
    detail: "Enter latitude and longitude below. A saved location is needed to set a geographic radius.",
    formOpen: true,
  });
  assert.equal(locationSectionState({}).kind, "loading");
  assert.match(locationSectionState({}).detail, /Checking saved observing location/);
  const failed = locationSectionState({ error: "Star Party is offline or unreachable." });
  assert.equal(failed.kind, "error");
  assert.equal(failed.detail, "Star Party is offline or unreachable.");
  assert.equal(failed.kind === "error" && failed.retry, true);
});

test("radius slider is enabled for a public party with a saved location and tracks value updates", () => {
  const ready = { data: { location: saved } };
  const any = radiusSliderState({ visibility: "public", setup: ready, radiusIndex: 0, radiusChoices: choices });
  assert.equal(any.enabled, true);
  assert.equal(any.value, 0);
  assert.equal(any.label, "Any distance");
  assert.equal(any.disabledReason, null);

  const updated = radiusSliderState({ visibility: "public", setup: ready, radiusIndex: 4, radiusChoices: choices });
  assert.equal(updated.enabled, true);
  assert.equal(updated.value, 4);
  assert.equal(updated.miles, 250);
  assert.equal(updated.label, "250 mi");
});

test("radius slider stays disabled with an inline reason for each blocked state", () => {
  const ready = { data: { location: saved } };
  const cases = [
    {
      name: "unlisted",
      state: radiusSliderState({ visibility: "unlisted", setup: ready, radiusIndex: 3, radiusChoices: choices }),
      reason: /Public/,
    },
    {
      name: "invite",
      state: radiusSliderState({ visibility: "invite", setup: ready, radiusIndex: 3, radiusChoices: choices }),
      reason: /Public/,
    },
    {
      name: "loading",
      state: radiusSliderState({ visibility: "public", setup: {}, radiusIndex: 3, radiusChoices: choices }),
      reason: /Checking your saved observing location/,
    },
    {
      name: "missing location",
      state: radiusSliderState({
        visibility: "public",
        setup: { data: { location: null } },
        radiusIndex: 3,
        radiusChoices: choices,
      }),
      reason: /Save an observing location/,
    },
    {
      name: "load failure",
      state: radiusSliderState({
        visibility: "public",
        setup: { error: "Could not connect." },
        radiusIndex: 3,
        radiusChoices: choices,
      }),
      reason: /Retry/,
    },
  ] as const;

  for (const item of cases) {
    assert.equal(item.state.enabled, false, item.name);
    assert.equal(item.state.value, 0, item.name);
    assert.equal(item.state.label, "Any distance", item.name);
    assert.match(item.state.disabledReason ?? "", item.reason, item.name);
  }
});

test("create screen keeps desktop-only hosting and wires location plus slider feedback", () => {
  const screen = readFileSync(new URL("../app/party/create.tsx", import.meta.url), "utf8");
  assert.match(screen, /if \(isDesktopHostShell\(\)\) return <CreateParty \/>;\s*return <PhoneCreateParty \/>;/);
  assert.match(screen, /Start a PC \/ GPU party on the computer running Star Party\./);
  assert.match(screen, /observingLocationFromUser/);
  assert.match(screen, /locationSectionState/);
  assert.match(screen, /radiusSliderState/);
  assert.match(screen, /disabledReason/);
  assert.match(screen, /startOpen/);
  assert.doesNotMatch(screen, /hasLocation/);
});
