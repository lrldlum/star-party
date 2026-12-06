/* Sky Checker rating. SPEC: the worst of the checks, client-side.
   Go < Fair < No-go. Twilight (sun above −18°) is not rated.
   Seeing never makes an hour no-go. Dew "high" and a bright moon cap at Fair.
   A narrowband filter (Ha, OIII, SII, dual- or tri-band) skips the moon cap.
   Thresholds are the US ones (°F, mph). Metric inputs are converted first. */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.SkyRating = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  var ORDER = { g: 0, m: 1, n: 2 };
  var MPH = 2.2369362920544;
  var HOURS = [18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5];
  // 7Timer is 1 (best) .. 8 (worst). The grid is 1–5 with 5 best.
  var TO_FIVE = [5, 5, 4, 3, 2, 2, 1, 1];

  function worst(a, b) { return ORDER[b] > ORDER[a] ? b : a; }
  function toFive(v) {
    if (v == null || v === "") return null;
    var i = Math.round(Number(v)) - 1;
    return i >= 0 && i < TO_FIVE.length ? TO_FIVE[i] : null;
  }
  function combinedCloud(total, low, mid, high) {
    if (low != null && mid != null && high != null) {
      return Math.round(100 * (1 - (1 - low / 100) * (1 - mid / 100) * (1 - high / 100)));
    }
    return total == null ? null : Math.round(Number(total));
  }
  function dewpointF(tf, rh) {
    var t = (tf - 32) / 1.8, a = 17.62, b = 243.12;
    var g = Math.log(rh / 100) + (a * t) / (b + t);
    var td = (b * g) / (a - g);
    return td * 1.8 + 32;
  }
  function fToCDelta(f) { return f / 1.8; }
  function cToF(c) { return c * 1.8 + 32; }
  function msToMph(ms) { return ms * MPH; }
  function msToKmh(ms) { return ms * 3.6; }

  function cloudCls(v) { return v == null ? null : (v <= 20 ? "g" : v <= 50 ? "m" : "n"); }
  function trCls(v) { return v == null ? null : (v >= 3 ? "g" : v === 2 ? "m" : "n"); }
  function seeCls(v) { return v == null ? null : (v >= 3 ? "g" : "m"); }
  function rhCls(v) { return v == null ? null : (v < 85 ? "g" : v < 95 ? "m" : "n"); }
  function windCls(mph, gust) {
    if (mph == null) return null;
    var g = gust == null ? mph : gust;
    if (mph <= 10 && g <= 15) return "g";
    if (mph <= 20 && g <= 30) return "m";
    return "n";
  }
  function dewCls(spreadF) {
    if (spreadF == null) return null;
    if (spreadF <= 3) return "n";
    if (spreadF <= 7) return "m";
    return "g";
  }
  function narrowband(filter) {
    return /h[\s-]?a|hα|o\s?iii|o3|s\s?ii|s2|dual|tri[\s-]?band|enhanc|extreme|nbz|ultimate/i.test(filter || "");
  }

  /** One hour. Temperatures and the dew spread are °F; wind is mph. */
  function rateHour(h) {
    if (h.twilight || (h.sunAlt != null && h.sunAlt > -18)) {
      return { rating: "t", dew: dewCls(h.spreadF), reasons: ["twilight"] };
    }
    var rating = "g";
    var reasons = [];
    var cloud = cloudCls(h.cloud);
    if (cloud) { rating = worst(rating, cloud); if (cloud !== "g") reasons.push("cloud"); }
    if (!h.ignoreTransparency) {
      var tr = trCls(h.transparency);
      if (tr) { rating = worst(rating, tr); if (tr !== "g") reasons.push("transparency"); }
    }
    if (!h.ignoreSeeing && seeCls(h.seeing) === "m") {
      rating = worst(rating, "m");
      reasons.push("seeing");
    }
    var wind = windCls(h.windMph, h.gustMph);
    if (wind) { rating = worst(rating, wind); if (wind !== "g") reasons.push("wind"); }
    var dew = dewCls(h.spreadF);
    if (dew === "n") { rating = worst(rating, "m"); reasons.push("dew"); }
    else if (dew === "m") reasons.push("dew-watch");
    var moonUp = h.moonAlt != null && h.moonAlt >= 10 && (h.moonIllumPct != null && h.moonIllumPct >= 25);
    if (moonUp && !h.narrowband) { rating = worst(rating, "m"); reasons.push("moon"); }
    return { rating: rating, dew: dew, reasons: reasons };
  }

  function bestWindow(hours, useTarget) {
    var best = [0, 0], i = 0;
    while (i < hours.length) {
      var ok = hours[i].rating === "g" && (!useTarget || hours[i].targetAlt == null || hours[i].targetAlt >= 30);
      if (ok) {
        var j = i;
        while (j < hours.length && hours[j].rating === "g" && (!useTarget || hours[j].targetAlt == null || hours[j].targetAlt >= 30)) j++;
        if (j - i > best[1] - best[0]) best = [i, j];
        i = j;
      } else i++;
    }
    return best[1] > best[0] ? { start: best[0], end: best[1] } : null;
  }
  function hourLabel(h) {
    var hr = ((h % 24) + 24) % 24;
    return (hr % 12 || 12) + (hr < 12 ? " AM" : " PM");
  }
  function bestText(hours, win) {
    if (!win) return null;
    var last = hours[win.end - 1].localHour;
    return hourLabel(hours[win.start].localHour) + " – " + hourLabel(last + 1);
  }
  function verdict(hours) {
    var go = 0, fair = 0;
    hours.forEach(function (h) { if (h.rating === "g") go++; else if (h.rating === "m") fair++; });
    if (go >= 9) return { rating: "g", label: "Excellent", go: go, fair: fair };
    if (go >= 5) return { rating: "g", label: "Good", go: go, fair: fair };
    if (go + fair >= 5) return { rating: "m", label: "Fair", go: go, fair: fair };
    return { rating: "n", label: "Poor", go: go, fair: fair };
  }

  return {
    HOURS: HOURS, toFive: toFive, combinedCloud: combinedCloud, cToF: cToF, msToMph: msToMph, msToKmh: msToKmh,
    cloudCls: cloudCls, trCls: trCls, seeCls: seeCls, rhCls: rhCls, windCls: windCls, dewCls: dewCls,
    narrowband: narrowband, rateHour: rateHour, bestWindow: bestWindow, bestText: bestText, hourLabel: hourLabel,
    verdict: verdict, fToCDelta: fToCDelta, dewpointF: dewpointF,
  };
});
