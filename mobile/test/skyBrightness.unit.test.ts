import test from "node:test";
import assert from "node:assert/strict";
import { skyBrightnessDetail, skyBrightnessLabel } from "../src/skyBrightness";

test("sky brightness labels sit beside a Bortle class", () => {
  assert.equal(skyBrightnessLabel(null), null);
  assert.equal(skyBrightnessLabel({}), null);
  assert.equal(skyBrightnessLabel({ sky_flux_per_s: 12.34 }), "12.3 ADU/s");
  assert.equal(skyBrightnessLabel({ sky_flux_per_s: 1.234 }), "1.23 ADU/s");
  assert.equal(
    skyBrightnessDetail({ sky_flux_per_s: 12.34, sky_median_adu: 740.2, sky_mad_adu: 8.16 }),
    "12.3 ADU/s · 740 ADU · MAD 8.2",
  );
});
