// Re-shoot docs/design/sky_checker/built from the host pages. Same filenames as the design set.
const puppeteer = require("/tmp/shot/node_modules/puppeteer-core");
const path = require("node:path");

const host = path.resolve(__dirname, "../app/static/host");
const out = path.resolve(__dirname, "../../docs/design/sky_checker/built");
const chrome = process.env.CHROME || "/usr/local/bin/google-chrome";

(async () => {
  const browser = await puppeteer.launch({ executablePath: chrome, args: ["--no-sandbox", "--disable-gpu", "--font-render-hinting=none"] });
  async function shot(file, { w, h, scale, full, dest }) {
    const page = await browser.newPage();
    await page.setViewport({ width: w, height: h, deviceScaleFactor: scale });
    await page.goto("file://" + path.join(host, file), { waitUntil: "networkidle0" });
    await new Promise((r) => setTimeout(r, 250));
    if (!full && file.startsWith("sky")) {
      const info = await page.evaluate(() => {
        const m = document.querySelector(".main");
        if (!m) return { bad: [], over: [] };
        const bad = [...m.querySelectorAll("*")].filter((e) => !e.closest("svg") && e.children.length === 0 && e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflow !== "visible").map((e) => String(e.className || "") + ":" + (e.textContent || "").slice(0, 24));
        const over = [...m.querySelectorAll(".glass,.kvi")].filter((e) => e.getBoundingClientRect().bottom > 800).map((e) => String(e.className || "").slice(0, 40));
        return { bad: bad.slice(0, 8), over };
      });
      if (info.bad.length || info.over.length) console.log("overflow", file, JSON.stringify(info));
    }
    await page.screenshot({ path: dest, fullPage: !!full });
    await page.close();
    console.log("shot", path.basename(dest));
  }
  const windows = [
    ["sky.html", "sky_checker_windows"],
    ["sky_red.html", "sky_checker_windows_red"],
    ["sky_moonup.html", "sky_checker_moonup_state"],
    ["sky_moonup_red.html", "sky_checker_moonup_state_red"],
    ["bortle.html", "bortle_profile_windows"],
    ["bortle_red.html", "bortle_profile_windows_red"],
  ];
  for (const [file, name] of windows) {
    await shot(file, { w: 1280, h: 800, scale: 1, dest: path.join(out, `${name}.png`) });
    if (!file.includes("moonup")) await shot(file, { w: 1280, h: 800, scale: 2, dest: path.join(out, `${name}@2x.png`) });
  }
  const phones = [
    ["sky_iphone.html", "sky_checker_iphone"],
    ["sky_iphone_red.html", "sky_checker_iphone_red"],
    ["bortle_iphone.html", "bortle_profile_iphone"],
    ["bortle_iphone_red.html", "bortle_profile_iphone_red"],
  ];
  for (const [file, name] of phones) {
    await shot(file, { w: 390, h: 844, scale: 3, full: true, dest: path.join(out, `${name}.png`) });
  }
  for (const [win, phone, tag] of [
    ["ctx_windows.html", "ctx_phone.html", ""],
    ["ctx_windows_red.html", "ctx_phone_red.html", "_red"],
  ]) {
    await shot(win, { w: 1000, h: 900, scale: 2, full: true, dest: `/tmp/ctxw${tag}.png` });
    await shot(phone, { w: 390, h: 900, scale: 2, full: true, dest: `/tmp/ctxp${tag}.png` });
  }
  await browser.close();
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
