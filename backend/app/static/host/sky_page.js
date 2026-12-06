/* Renders the host Sky Checker. Demo nights match the approved mockup (Dark Site, ME).
   The Windows Electron shell should link "Sky" (under Tonight) to /static/host/sky.html
   and pass ?party=<id>. This page is the content pane; ?frame=window adds a sidebar
   only for the design screenshots. */
(function () {
  var R = SkyRating;
  var q = new URLSearchParams(location.search);
  var red = q.get("red") === "1";
  var frame = q.get("frame") || "content";
  var demo = q.get("demo") || (q.get("party") ? "live" : "1");
  var showTarget = q.get("target") !== "0";
  var units = q.get("units") === "metric" ? "metric" : "us";
  if (red) document.body.classList.add("red");

  var SITE = { name: "Dark Site, ME", lat: 44.91, lon: -69.63, labelLat: "44.91° N", labelLon: "69.63° W", bortle: 3, party: "Orion party" };
  var NIGHTS = {
    "12-6": { dow: "Sun", dn: 6, tag: "Tonight", low: [40, 25, 12, 5, 2, 0, 0, 0, 2, 5, 12, 24], mid: [35, 20, 10, 4, 1, 0, 0, 2, 3, 6, 10, 18], high: [20, 15, 12, 10, 8, 6, 4, 5, 6, 9, 14, 20], see: [2, 2, 3, 3, 4, 4, 4, 4, 3, 3, 2, 2], tr: [1, 2, 3, 3, 4, 4, 4, 4, 3, 3, 2, 2], rh: [88, 82, 76, 70, 66, 63, 62, 64, 68, 74, 80, 86], t: [24, 22, 21, 19, 18, 17, 16, 16, 15, 15, 15, 16], w: [12, 10, 8, 6, 4, 3, 3, 4, 5, 7, 9, 12], g: [22, 18, 14, 11, 8, 6, 6, 7, 9, 13, 16, 21], moon: [-45, -54.7, -63.1, -68.4, -68, -62.3, -53.7, -44, -33.9, -23.9, -14.2, -5.1], m42: [-0.6, 9.8, 19.5, 28.1, 34.8, 38.9, 39.5, 36.7, 30.9, 22.9, 13.5, 3.3], dusk: "5:43 PM", dawn: "5:16 AM", dark: "11h 34m", moonLine: "Rises 6:04 AM · after dawn", illum: 3.3, phase: "waning crescent", waxing: false },
    "12-7": { dow: "Mon", dn: 7, tag: "", low: [6, 4, 3, 3, 3, 2, 2, 3, 4, 5, 6, 8], mid: [4, 4, 6, 8, 10, 10, 12, 10, 8, 6, 6, 8], high: [22, 28, 32, 34, 36, 30, 26, 22, 16, 8, 8, 12], see: [3, 3, 3, 2, 2, 3, 3, 3, 3, 4, 4, 3], tr: [3, 3, 3, 2, 2, 3, 3, 3, 3, 4, 4, 3], rh: [66, 68, 70, 72, 74, 72, 70, 68, 66, 64, 64, 66], t: [26, 25, 24, 24, 23, 22, 21, 21, 20, 20, 20, 21], w: [14, 15, 16, 14, 12, 10, 9, 8, 8, 8, 9, 10], g: [24, 26, 28, 24, 20, 16, 15, 14, 14, 13, 14, 16], moon: [-38.3, -48.5, -58.2, -66.5, -71.3, -69.7, -62.9, -53.8, -43.9, -33.8, -23.8, -14.3], m42: [0.1, 10.4, 20.1, 28.6, 35.2, 39, 39.5, 36.4, 30.4, 22.3, 12.8, 2.6], dusk: "5:43 PM", dawn: "5:17 AM", dark: "11h 35m", moonLine: "Rises 7:07 AM · after dawn", illum: 0.8, phase: "new moon", waxing: false },
    "12-8": { dow: "Tue", dn: 8, tag: "", low: [90, 95, 95, 92, 90, 88, 85, 70, 50, 30, 20, 15], mid: [60, 70, 80, 80, 70, 60, 50, 40, 30, 20, 15, 10], high: [50, 60, 70, 60, 55, 50, 40, 30, 20, 15, 10, 10], see: [1, 1, 1, 2, 2, 2, 2, 2, 3, 3, 3, 3], tr: [1, 1, 1, 1, 1, 1, 2, 2, 2, 3, 3, 3], rh: [97, 98, 98, 98, 97, 96, 95, 92, 88, 82, 78, 76], t: [29, 29, 30, 30, 30, 29, 28, 26, 24, 22, 20, 19], w: [16, 18, 20, 22, 19, 16, 14, 12, 10, 9, 8, 8], g: [26, 30, 34, 36, 32, 28, 24, 20, 17, 15, 14, 14], moon: [-30, -40, -50, -60, -68, -72, -70, -62, -53, -42, -32, -22], m42: [0, 10, 20, 28, 35, 39, 39, 36, 30, 22, 13, 3], dusk: "5:43 PM", dawn: "5:18 AM", dark: "11h 35m", moonLine: "Rises 8:04 AM · after dawn", illum: 0.2, phase: "new moon", waxing: true },
    "12-9": { dow: "Wed", dn: 9, tag: "", low: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2], mid: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 3], high: [8, 6, 4, 3, 2, 2, 2, 3, 4, 5, 6, 6], see: [4, 4, 4, 5, 5, 5, 5, 4, 4, 4, 3, 3], tr: [4, 4, 5, 5, 5, 5, 5, 5, 4, 4, 4, 3], rh: [58, 60, 62, 64, 66, 70, 74, 78, 82, 86, 90, 92], t: [14, 12, 11, 9, 8, 7, 6, 5, 4, 3, 2, 2], w: [5, 4, 3, 3, 2, 2, 2, 3, 3, 3, 4, 5], g: [9, 8, 6, 5, 4, 4, 4, 5, 5, 6, 7, 8], moon: [-22.3, -32.2, -42.3, -52.3, -61.8, -69.6, -72.7, -69.1, -61.1, -51.5, -41.4, -31.2], m42: [1.4, 11.7, 21.3, 29.6, 35.9, 39.3, 39.2, 35.8, 29.4, 21.1, 11.5, 1.2], dusk: "5:43 PM", dawn: "5:19 AM", dark: "11h 36m", moonLine: "Rises 8:52 AM · after dawn", illum: 1.4, phase: "waxing crescent", waxing: true },
    "12-16": { dow: "Wed", dn: 16, tag: "Moon up", low: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 4], mid: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], high: [4, 3, 3, 2, 2, 3, 3, 4, 4, 5, 5, 6], see: [4, 4, 4, 4, 4, 4, 4, 4, 4, 3, 3, 3], tr: [4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 3, 3], rh: [60, 62, 64, 64, 66, 66, 68, 70, 72, 74, 76, 78], t: [22, 21, 19, 18, 17, 16, 15, 14, 14, 13, 13, 12], w: [4, 4, 3, 3, 3, 3, 4, 4, 5, 5, 6, 6], g: [7, 7, 6, 6, 6, 6, 7, 8, 9, 9, 10, 10], moon: [41.2, 35.9, 28.4, 19.4, 9.7, -0.4, -10.5, -20.2, -29, -36.4, -41.6, -43.8], m42: [6.2, 16.2, 25.3, 32.8, 37.8, 39.7, 38, 33.2, 25.8, 16.8, 6.9, -3.6], dusk: "5:44 PM", dawn: "5:24 AM", dark: "11h 40m", moonLine: "Up at dusk · sets 11:28 PM", illum: 49.8, phase: "first quarter", waxing: true },
  };

  function prepare(raw, narrow) {
    var hours = R.HOURS.map(function (localHour, i) {
      var td = R.dewpointF(raw.t[i], raw.rh[i]);
      var cloud = R.combinedCloud(null, raw.low[i], raw.mid[i], raw.high[i]);
      var rated = R.rateHour({
        twilight: localHour === 5, cloud: cloud, seeing: raw.see[i], transparency: raw.tr[i],
        windMph: raw.w[i], gustMph: raw.g[i], spreadF: raw.t[i] - td,
        moonAlt: raw.moon[i], moonIllumPct: raw.illum, narrowband: narrow,
      });
      return {
        localHour: localHour, rating: rated.rating, dew: rated.dew, cloud: cloud,
        low: raw.low[i], mid: raw.mid[i], high: raw.high[i], see: raw.see[i], tr: raw.tr[i],
        rh: raw.rh[i], tempF: raw.t[i], dewF: Math.round(td), wind: raw.w[i], gust: raw.g[i],
        moonAlt: raw.moon[i], targetAlt: raw.m42[i], na: false,
      };
    });
    var win = R.bestWindow(hours, showTarget);
    var ratedOnly = hours.filter(function (h) { return h.rating !== "t"; });
    var avg = Math.round(ratedOnly.reduce(function (s, h) { return s + h.cloud; }, 0) / Math.max(1, ratedOnly.length));
    return { raw: raw, hours: hours, win: win, best: R.bestText(hours, win), verdict: R.verdict(hours), avg: avg };
  }

  function chip(n, size) { return '<span class="bch b' + n + " " + (size || "md") + '">B' + n + "</span>"; }
  function dot(r) { return '<span class="rt ' + r + '">' + ({ g: "✓", m: "!", n: "✕", t: "–" }[r]) + "</span>"; }
  function strip(hours) { return '<div class="strip">' + hours.map(function (h) { return '<i class="' + h.rating + '"></i>'; }).join("") + "</div>"; }
  function tint(cls) { return cls === "g" ? "tg" : cls === "m" ? "tm" : cls === "n" ? "tn" : ""; }

  function grid(night) {
    function row(label, cells) {
      return '<div class="gr"><div class="rl">' + label + "</div>" + cells + "</div>";
    }
    var head = night.hours.map(function (h) { return '<div class="c">' + R.hourLabel(h.localHour).replace(" ", "<br>") + "</div>"; }).join("");
    var rate = night.hours.map(function (h) { return '<div class="c">' + dot(h.rating) + "<div class='pill'>" + ({ g: "GO", m: "FAIR", n: "NO", t: "TWL" }[h.rating]) + "</div></div>"; }).join("");
    function nums(fn, clsOf) {
      return night.hours.map(function (h) {
        if (h.na) return '<div class="c">n/a</div>';
        var v = fn(h);
        return '<div class="c ' + tint(clsOf(h)) + '">' + v + "</div>";
      }).join("");
    }
    var temp = function (h) { return units === "us" ? Math.round(h.tempF) + "°" : Math.round((h.tempF - 32) / 1.8) + "°"; };
    var dew = function (h) {
      var drop = h.dew && h.dew !== "g" ? "💧" : "";
      var v = units === "us" ? h.dewF : Math.round((h.dewF - 32) / 1.8);
      return drop + v + "°";
    };
    var wind = function (h) {
      if (units === "us") return h.wind + "/" + h.gust;
      return Math.round(h.wind * 1.609) + "/" + Math.round(h.gust * 1.609);
    };
    return '<div class="gw">' +
      row("", head) +
      row("Go / no-go", rate) +
      row("Cloud", nums(function (h) { return h.cloud + "%"; }, function (h) { return R.cloudCls(h.cloud); })) +
      row("Low", nums(function (h) { return h.low + "%"; }, function (h) { return R.cloudCls(h.low); })) +
      row("Mid", nums(function (h) { return h.mid + "%"; }, function (h) { return R.cloudCls(h.mid); })) +
      row("High", nums(function (h) { return h.high + "%"; }, function (h) { return R.cloudCls(h.high); })) +
      row("Seeing", nums(function (h) { return h.see == null ? "n/a" : h.see; }, function (h) { return R.seeCls(h.see) || ""; })) +
      row("Transparency", nums(function (h) { return h.tr == null ? "n/a" : h.tr; }, function (h) { return R.trCls(h.tr) || ""; })) +
      row("Humidity", nums(function (h) { return h.rh + "%"; }, function (h) { return R.rhCls(h.rh); })) +
      row("Dew point", nums(dew, function (h) { return h.dew === "g" ? "" : h.dew === "n" ? "n" : "m"; })) +
      row("Wind / gust", nums(wind, function (h) { return R.windCls(h.wind, h.gust); })) +
      row("Temperature", nums(temp, function () { return ""; })) +
      row("Moon alt", nums(function (h) { return h.moonAlt > 0 ? Math.round(h.moonAlt) + "°" : "–"; }, function () { return ""; })) +
      (showTarget ? row("M42 altitude", nums(function (h) { return h.targetAlt > 0 ? Math.round(h.targetAlt) + "°" : "–"; }, function (h) { return h.targetAlt >= 30 ? "g" : ""; })) : "") +
      '<div class="tag">Best · ' + (night.best || "none") + "</div></div>";
  }

  function side() {
    var items = ["Tonight", "Sky", "Vote", "Live", "Telescopes / Array", "Quality", "Calibration", "Masters", "Archive", "Chat", "Gallery"];
    return '<aside class="side"><div class="brand">Star Party<span>Host app</span></div>' +
      items.map(function (n) { return '<div class="ni' + (n === "Sky" ? " on" : "") + '">' + n + "</div>"; }).join("") +
      "</aside>";
  }

  function windowHTML(nights, current, degraded) {
    var kpis = '<div class="kpis">' +
      '<div class="kvi"><div class="k">Best window tonight</div><div class="v">' + (current.best || "none") + "</div>" + strip(current.hours) + '<div class="s">M42 above 30°</div></div>' +
      '<div class="kvi"><div class="k">Astronomical darkness</div><div class="v">' + current.raw.dark + '</div><div class="s">dusk ' + current.raw.dusk + " · dawn " + current.raw.dawn + "</div></div>" +
      '<div class="kvi"><div class="k">Moon</div><div class="v">' + Math.round(current.raw.illum) + "% · " + current.raw.phase + '</div><div class="s">' + current.raw.moonLine + "</div></div>" +
      '<div class="kvi"><div class="k">Party site</div><div class="v" style="font-size:18px">' + SITE.name + " " + chip(SITE.bortle, "md") + '</div><div class="s">' + SITE.labelLat + " · " + SITE.labelLon + "</div><div class=\"s\">Host sets the site · all members see it</div></div></div>";
    var tabs = nights.map(function (n, i) {
      return '<button class="tab' + (i === 0 ? " on" : "") + '" data-i="' + i + '">' + ({ g: "✓", m: "!", n: "✕" }[n.verdict.rating] || "–") + " " + (n.raw.tag || (n.raw.dow + " " + n.raw.dn)) + "</button>";
    }).join("");
    var next = nights.slice(1).map(function (n) {
      return '<div class="glass nc"><b>' + n.raw.dow + " " + n.raw.dn + "</b> " + n.verdict.label + strip(n.hours) +
        '<div class="s">Cloud avg ' + n.avg + "% · Best " + (n.best || "none") + " · Moon " + Math.round(n.raw.illum) + "%</div></div>";
    }).join("");
    var ban = degraded ? '<div class="ban">A source is down. Seeing or transparency shows n/a and is left out of the rating. Last good forecast stays on screen.</div>' : "";
    return (frame === "window" ? side() : "") + '<div class="main"><div class="h1">Sky Checker ' + chip(SITE.bortle, "sm") + '</div><div class="sub">' + SITE.party + " · " + SITE.labelLat + " " + SITE.labelLon + " · forecast updated 3:00 PM</div>" +
      '<div class="row" style="margin-top:8px"><button class="hb' + (showTarget ? " on" : "") + '" id="tgt">M42 altitude</button><button class="hb" id="units">' + (units === "us" ? "°F · mph" : "°C · km/h") + '</button><button class="btn" id="refresh">Refresh</button></div>' +
      ban + kpis + '<div class="cols"><div class="glass gcard"><div class="tabs" id="tabs">' + tabs + '</div><div id="grid">' + grid(current) + '</div>' +
      '<div class="foot">Rating = worst of cloud, transparency and wind. Seeing, dew and a bright moon cap an hour at Fair. Drop = dew risk. ' +
      '<a href="https://open-meteo.com/">Weather data by Open-Meteo.com</a> · Seeing and transparency by <a href="https://7timer.info/">7Timer!</a></div></div>' +
      '<div class="rcol"><div class="k">Next nights</div>' + next +
      '<div class="glass"><div class="k">How it is rated</div><div class="s">' + dot("g") + " Go · cloud ≤ 20%, wind ≤ 10 mph</div><div class=\"s\">" + dot("m") + " Fair · cloud 21–50%, dew, moon</div><div class=\"s\">" + dot("n") + " No-go · cloud &gt; 50%</div><div class=\"s\">" + dot("t") + " Twilight · sun above −18°</div></div></div></div></div>";
  }

  function phoneHTML(nights, current, degraded) {
    var rows = current.hours.map(function (h) {
      return "<tr><td>" + R.hourLabel(h.localHour) + "</td><td>" + dot(h.rating) + "</td><td>" + h.cloud + "</td><td>" + h.low + "</td><td>" + h.mid + "</td><td>" + h.high +
        "</td><td>" + (h.see == null ? "n/a" : h.see) + "</td><td>" + (h.tr == null ? "n/a" : h.tr) + "</td><td>" + h.rh + "</td><td>" + (h.dew !== "g" ? "💧" : "") + h.dewF + "°</td><td>" + h.wind + "/" + h.gust + "</td><td>" + Math.round(h.tempF) + "°</td></tr>";
    }).join("");
    return '<div class="phone"><button class="back">Tonight</button><div class="k">Orion party · Sky</div><div class="h1">Sky Checker</div>' +
      '<div class="row">' + chip(SITE.bortle, "md") + "<span>" + SITE.name + " · " + SITE.labelLat + "</span></div>" +
      (degraded ? '<div class="ban">Seeing or transparency is missing from a source. Those rows are n/a.</div>' : "") +
      '<div class="glass" style="margin-top:12px"><div class="k">Best tonight</div><div class="v">' + (current.best || "none") + " · " + current.verdict.label + "</div>" + strip(current.hours) + "</div>" +
      '<div class="glass" style="margin-top:10px"><div class="s">Darkness ' + current.raw.dark + " · dusk " + current.raw.dusk + "</div><div class=\"s\">Moon " + Math.round(current.raw.illum) + "% " + current.raw.phase + " · " + current.raw.moonLine + "</div><div class=\"s\">Cloud avg " + current.avg + "%</div></div>" +
      "<h3>Hour by hour</h3><div style='overflow:auto'><table class='hours'><tr><th>Time</th><th></th><th>Tot</th><th>Lo</th><th>Mid</th><th>Hi</th><th>See</th><th>Tr</th><th>RH</th><th>Dew</th><th>Wind</th><th>Temp</th></tr>" + rows + "</table></div>" +
      '<div class="foot"><a href="https://open-meteo.com/">Weather data by Open-Meteo.com</a><br>Seeing and transparency by <a href="https://7timer.info/">7Timer!</a>. Moon and darkness are computed on this device.</div></div>';
  }

  function paint(keys, degraded) {
    var nights = keys.map(function (k) { return prepare(NIGHTS[k], false); });
    var current = nights[0];
    var root = document.getElementById("app");
    root.className = frame === "window" ? "win" : "";
    root.innerHTML = frame === "phone" ? phoneHTML(nights, current, degraded) : windowHTML(nights, current, degraded);
    var tabs = document.getElementById("tabs");
    if (tabs) tabs.addEventListener("click", function (ev) {
      var b = ev.target.closest("button"); if (!b) return;
      document.querySelectorAll(".tab").forEach(function (t) { t.classList.remove("on"); });
      b.classList.add("on");
      document.getElementById("grid").innerHTML = grid(nights[Number(b.dataset.i)]);
    });
  }

  var keys = demo === "moon" ? ["12-16", "12-6", "12-7", "12-8"] : ["12-6", "12-7", "12-8", "12-9"];
  paint(keys, q.get("degraded") === "1");
})();
