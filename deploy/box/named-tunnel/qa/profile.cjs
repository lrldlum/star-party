const { chromium } = require((process.env.PW_DIR || "/workspace/astro/pw") + "/node_modules/playwright-core");
const BASE = process.argv[2]; const email = process.argv[3];
(async () => {
  const lr = await fetch(BASE + "/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password: "smoke-pass-1234" }) });
  const { token } = await lr.json();
  const browser = await chromium.launch({ executablePath: process.env.CHROME || (process.env.HOME + "/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome"), args: ["--no-sandbox"] });
  const ctx = await browser.newContext();
  const host = new URL(BASE).hostname;
  await ctx.addCookies([{ name: "st_session", value: token, domain: host, path: "/", secure: true, httpOnly: true }]);
  await ctx.addInitScript((t) => { try { localStorage.setItem("sp_bob_st_token", t); } catch {} }, token);
  const res = {};
  for (const prof of ["bob", "carol"]) {
    const page = await ctx.newPage(); const reqs = [];
    page.on("request", async (r) => { if (r.url().includes("/api/")) { const h = await r.allHeaders(); reqs.push({ path: new URL(r.url()).pathname, bearer: !!h.authorization, cookie: !!h.cookie }); } });
    await page.goto(`${BASE}/?profile=${prof}`, { waitUntil: "networkidle", timeout: 60000 });
    await page.waitForTimeout(3000);
    const text = (await page.evaluate(() => document.body.innerText)).slice(0, 4000);
    res[prof] = { reqs, any_cookie_sent: reqs.some((r) => r.cookie), bearer_requests: reqs.filter((r) => r.bearer).length,
      shows_smoke_name: /Smoke host/.test(text), shows_sign_in: /sign in|log in|create account/i.test(text), session_profile: await page.evaluate(() => sessionStorage.getItem("sp_active_profile")) };
    await page.screenshot({ path: `${process.env.SHOT_DIR || "/tmp"}/profile_${prof}.png` });
  }
  console.log(JSON.stringify(res, null, 1)); await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
