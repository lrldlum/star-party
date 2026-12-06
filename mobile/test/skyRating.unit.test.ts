import assert from "node:assert/strict";
import { test } from "node:test";
import {
  bestText, bestWindow, combinedCloud, dewpointF, narrowbandFilter, nightVerdict, rateHour, toFive, type RatedHour,
} from "../src/skyRating";

// Fictional Orion night from docs/design/sky_checker (Sun Dec 6). 5 AM is twilight.
const NIGHT = {
  low: [40, 25, 12, 5, 2, 0, 0, 0, 2, 5, 12, 24],
  mid: [35, 20, 10, 4, 1, 0, 0, 2, 3, 6, 10, 18],
  high: [20, 15, 12, 10, 8, 6, 4, 5, 6, 9, 14, 20],
  see: [2, 2, 3, 3, 4, 4, 4, 4, 3, 3, 2, 2],
  tr: [1, 2, 3, 3, 4, 4, 4, 4, 3, 3, 2, 2],
  rh: [88, 82, 76, 70, 66, 63, 62, 64, 68, 74, 80, 86],
  t: [24, 22, 21, 19, 18, 17, 16, 16, 15, 15, 15, 16],
  w: [12, 10, 8, 6, 4, 3, 3, 4, 5, 7, 9, 12],
  g: [22, 18, 14, 11, 8, 6, 6, 7, 9, 13, 16, 21],
  moon: [-45, -54.7, -63.1, -68.4, -68, -62.3, -53.7, -44, -33.9, -23.9, -14.2, -5.1],
  m42: [-0.6, 9.8, 19.5, 28.1, 34.8, 38.9, 39.5, 36.7, 30.9, 22.9, 13.5, 3.3],
};
const HOURS = [18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5];

function night(illum = 3.3, narrowband = false): RatedHour[] {
  return HOURS.map((localHour, i) => {
    const spreadF = NIGHT.t[i] - dewpointF(NIGHT.t[i], NIGHT.rh[i]);
    const rated = rateHour({
      twilight: localHour === 5,
      cloud: combinedCloud(null, NIGHT.low[i], NIGHT.mid[i], NIGHT.high[i]),
      seeing: NIGHT.see[i], transparency: NIGHT.tr[i],
      windMph: NIGHT.w[i], gustMph: NIGHT.g[i], spreadF,
      moonAlt: NIGHT.moon[i], moonIllumPct: illum, narrowband,
    });
    return { localHour, rating: rated.rating, targetAlt: NIGHT.m42[i], spreadF };
  });
}

test("7Timer 1 is best and maps to 5; 8 maps to 1", () => {
  assert.equal(toFive(1), 5);
  assert.equal(toFive(8), 1);
  assert.equal(toFive(4), 3);
  assert.equal(combinedCloud(null, 2, 1, 8), 11);
});

test("Dec 6: 6 PM is no-go on cloud, 10 PM is go, 5 AM is twilight", () => {
  const hours = night();
  assert.equal(hours[0].rating, "n");
  assert.equal(hours[4].rating, "g");
  assert.equal(hours[11].rating, "t");
  const win = bestWindow(hours, true);
  assert.equal(bestText(hours, win), "10 PM – 3 AM");
  assert.equal(nightVerdict(hours).label, "Good");
});

test("a bright moon caps a clear hour at Fair, and a narrowband filter does not", () => {
  const clear = rateHour({ cloud: 0, seeing: 5, transparency: 5, windMph: 3, gustMph: 5, spreadF: 12, moonAlt: 40, moonIllumPct: 50 });
  assert.equal(clear.rating, "m");
  assert.ok(clear.reasons.includes("moon"));
  const nb = rateHour({ ...{ cloud: 0, seeing: 5, transparency: 5, windMph: 3, gustMph: 5, spreadF: 12, moonAlt: 40, moonIllumPct: 50 }, narrowband: true });
  assert.equal(nb.rating, "g");
  assert.equal(narrowbandFilter("Optolong L-eXtreme"), true);
  assert.equal(narrowbandFilter("UV/IR cut"), false);
});

test("seeing of 1 caps at Fair and never a no-go; missing seeing is ignored", () => {
  const poor = rateHour({ cloud: 0, seeing: 1, transparency: 5, windMph: 2, gustMph: 4, spreadF: 20, moonAlt: -20, moonIllumPct: 3 });
  assert.equal(poor.rating, "m");
  const blind = rateHour({ cloud: 5, seeing: null, transparency: null, ignoreSeeing: true, ignoreTransparency: true, windMph: 2, gustMph: 4, spreadF: 20, moonAlt: -20, moonIllumPct: 0 });
  assert.equal(blind.rating, "g");
});

test("dew high caps at Fair; a watch only flags", () => {
  const high = rateHour({ cloud: 0, seeing: 5, transparency: 5, windMph: 2, gustMph: 4, spreadF: 2, moonAlt: -10, moonIllumPct: 0 });
  assert.equal(high.rating, "m");
  assert.equal(high.dew, "n");
  const watch = rateHour({ cloud: 0, seeing: 5, transparency: 5, windMph: 2, gustMph: 4, spreadF: 5, moonAlt: -10, moonIllumPct: 0 });
  assert.equal(watch.rating, "g");
  assert.equal(watch.dew, "m");
});
