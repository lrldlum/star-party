// Post-deploy smoke: health, discovery, join, chat both ways (REST + WS), web v5 at /. Prints JSON; never prints tokens.
const BASE = process.argv[2].replace(/\/$/, "");
const tag = process.argv[3] || "x";
const out = { base: BASE, steps: {} };
const ok = (k, v, extra) => { out.steps[k] = { ok: !!v, ...(extra || {}) }; };
const j = async (path, opts = {}, token) => {
  const h = { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) };
  const r = await fetch(BASE + path, { ...opts, headers: { ...h, ...(opts.headers || {}) } });
  let body = null; try { body = await r.json(); } catch {}
  return { status: r.status, body };
};
const stamp = Date.now();
const mk = async (who) => {
  const email = `deploy-smoke-${tag}-${who}-${stamp}@example.com`;
  const r = await j("/api/auth/signup", { method: "POST", body: JSON.stringify({ email, password: "smoke-pass-1234", display_name: `Smoke ${who}`, share_consent: true }) });
  return { email, token: r.body?.token, id: r.body?.user?.id, status: r.status };
};
try {
  const h = await j("/api/health");
  ok("health", h.status === 200 && h.body?.service === "stacktogether", { status: h.status });
  const root = await fetch(BASE + "/"); const html = await root.text();
  const js = (html.match(/\/_expo\/static\/js\/web\/[^"]+\.js/) || [])[0];
  const jsr = js ? await fetch(BASE + js) : null;
  ok("web_v5_root", root.status === 200 && html.includes('content="same-origin"') && jsr?.status === 200, { status: root.status, bundle: js, bundle_status: jsr?.status });
  const A = await mk("host"), B = await mk("guest");
  out.accounts = [A.email, B.email]; out.user_ids = [A.id, B.id];
  ok("signup", A.token && B.token, { a: A.status, b: B.status });
  const p = await j("/api/parties", { method: "POST", body: JSON.stringify({ target: { name: "M31", ra: 10.68, dec: 41.27 }, name: `Deploy smoke ${tag}` }) }, A.token);
  const pid = p.body?.id; out.party_id = pid;
  const disc = await j("/api/parties?status=open", {}, B.token);
  ok("discovery", disc.body?.parties?.some((x) => x.id === pid), { status: p.status });
  const jn = await j(`/api/parties/${pid}/join`, { method: "POST" }, B.token);
  ok("join", jn.status === 200 && jn.body?.member_count === 2, { status: jn.status, member_count: jn.body?.member_count });
  // WS for both (auth frame), then chat both ways
  const wsBase = BASE.replace(/^http/, "ws");
  const open = (tok) => new Promise((res, rej) => {
    const ws = new WebSocket(`${wsBase}/ws/parties/${pid}`); const evs = [];
    ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token: tok }));
    ws.onmessage = (e) => { const d = JSON.parse(e.data); evs.push(d); if (d.hello) res({ ws, evs, hello: d }); };
    ws.onclose = (e) => rej(new Error("closed " + e.code)); setTimeout(() => rej(new Error("ws timeout")), 15000);
  });
  const wa = await open(A.token), wb = await open(B.token);
  ok("ws_hello", wa.hello.viewer_id === A.id && wb.hello.viewer_id === B.id && wb.hello.member_count === 2);
  const wait = (evs, pred, ms = 10000) => new Promise((res) => { const t0 = Date.now(); const iv = setInterval(() => { const f = evs.find(pred); if (f || Date.now() - t0 > ms) { clearInterval(iv); res(f); } }, 100); });
  const m1 = await j(`/api/parties/${pid}/chat`, { method: "POST", body: JSON.stringify({ body: "smoke host->guest", client_id: `s-${stamp}-1` }) }, A.token);
  const gotB = await wait(wb.evs, (e) => e.type === "chat" && e.message?.body === "smoke host->guest");
  wb.ws.send(JSON.stringify({ type: "chat", body: "smoke guest->host (ws)", client_id: `s-${stamp}-2` }));
  const gotA = await wait(wa.evs, (e) => e.type === "chat" && e.message?.body === "smoke guest->host (ws)");
  const hist = await j(`/api/parties/${pid}/messages`, {}, B.token);
  const bodies = (hist.body?.messages || []).map((m) => m.body);
  ok("chat_both_ways", m1.status === 200 && gotB && gotA && bodies.includes("smoke host->guest") && bodies.includes("smoke guest->host (ws)"),
     { rest_status: m1.status, guest_got_ws: !!gotB, host_got_ws: !!gotA });
  // invalid auth frame with a valid cookie must be 4401 (B3)
  const code = await new Promise((res) => { const ws = new WebSocket(`${wsBase}/ws/parties/${pid}`); ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token: "garbage" })); ws.onclose = (e) => res(e.code); setTimeout(() => res(-1), 10000); });
  ok("ws_invalid_token_4401", code === 4401, { code });
  wa.ws.close(); wb.ws.close();
  // unknown browser path / api 404
  const nsp = await fetch(BASE + "/no-such-page"); const na = await fetch(BASE + "/api/no-such");
  ok("spa_catchall", nsp.status === 200 && na.status === 404 && (na.headers.get("content-type") || "").includes("json"));
} catch (e) { out.error = String(e && e.message || e); }
console.log(JSON.stringify(out, null, 1));
