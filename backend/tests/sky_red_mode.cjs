// Assert a red-night page emits no non-red light and contains no emoji.
// Usage: node sky_red_mode.cjs <html-file> [<html-file>...]
const puppeteer = require("/tmp/shot/node_modules/puppeteer-core");
const { pathToFileURL } = require("node:url");

const chrome = process.env.CHROME || "/usr/local/bin/google-chrome";
const files = process.argv.slice(2);
if (!files.length) {
  console.error("no files");
  process.exit(1);
}

function badColor(css) {
  if (!css || css === "transparent" || css === "rgba(0, 0, 0, 0)") return false;
  const parts = [...String(css).matchAll(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([\d.]+))?\s*\)/g)];
  if (!parts.length) return css !== "none" && !String(css).startsWith("url(");
  return parts.some((m) => {
    const r = +m[1], g = +m[2], b = +m[3], a = m[4] == null ? 1 : +m[4];
    if (a < 0.05) return false;
    if (r < 48 && g < 24 && b < 24) return false;
    return !(g <= 36 && b <= 36 && r >= 48 && r >= g + b);
  });
}

const PROPS = ["color", "backgroundColor", "borderTopColor", "borderRightColor", "borderBottomColor", "borderLeftColor", "outlineColor", "caretColor", "textDecorationColor", "columnRuleColor"];

(async () => {
  const browser = await puppeteer.launch({
    executablePath: chrome,
    args: ["--no-sandbox", "--disable-gpu", "--font-render-hinting=none"],
  });
  let failed = 0;
  for (const file of files) {
    const page = await browser.newPage();
    await page.setViewport({ width: 1280, height: 800, deviceScaleFactor: 1 });
    await page.goto(pathToFileURL(file).href, { waitUntil: "load" });
    const problems = await page.evaluate((props) => {
      const emoji = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]|💧|⚠|✓|✕|★|☆|●/u;
      const texts = [];
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        if (emoji.test(node.textContent || "")) texts.push((node.textContent || "").trim().slice(0, 60));
      }
      function shown(el) {
        for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
          const s = getComputedStyle(n);
          if (s.display === "none" || s.visibility === "hidden") return false;
        }
        return true;
      }
      const colors = [];
      for (const el of document.querySelectorAll("body *")) {
        if (!shown(el)) continue;
        const s = getComputedStyle(el);
        for (const prop of props) {
          const value = s[prop];
          if (value) colors.push({ prop, value, tag: el.tagName, cls: (el.className && String(el.className).slice(0, 48)) || "" });
        }
        for (const prop of ["fill", "stroke"]) {
          const value = s[prop];
          if (value && value !== "none") colors.push({ prop, value, tag: el.tagName, cls: "svg" });
        }
      }
      return { texts, colors };
    }, PROPS);
    const colorHits = problems.colors.filter((c) => badColor(c.value)).slice(0, 16);
    if (problems.texts.length || colorHits.length) {
      failed += 1;
      console.error(file);
      for (const t of problems.texts.slice(0, 8)) console.error("  emoji:", JSON.stringify(t));
      for (const c of colorHits) console.error(`  color: ${c.prop}=${c.value} <${c.tag} .${c.cls}>`);
    } else {
      console.log("ok", file);
    }
    await page.close();
  }
  await browser.close();
  process.exit(failed ? 1 : 0);
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
