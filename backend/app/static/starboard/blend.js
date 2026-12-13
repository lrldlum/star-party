import {presets, recipe, payload} from "./presets.js";

const entry = document.createElement("a");
entry.href = "#blend";
entry.innerHTML = '<svg aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="1.7"><circle cx="9" cy="10" r="7"/><circle cx="15" cy="14" r="7"/></svg>Blend &amp; Integrate';
entry.onclick = event => {
  event.preventDefault();
  openStudio();
};
function attach() {
  const nav = document.querySelector(".sb-nav");
  if (nav && !nav.contains(entry)) nav.append(entry);
}
new MutationObserver(attach).observe(document.body, {childList:true, subtree:true});
attach();

async function request(path, body, binary = false) {
  const profile = sessionStorage.getItem("sp_active_profile");
  const token = localStorage.getItem(profile ? "sp_" + profile + "_st_token" : "st_token");
  const headers = token ? {Authorization: "Bearer " + token} : {};
  const options = {headers, cache:"no-store"};
  if (body) {
    headers["Content-Type"] = "application/json";
    Object.assign(options, {method:"POST", body:JSON.stringify(body)});
  }
  const response = await fetch("/api/stacks" + path, options);
  if (!response.ok) {
    const {detail} = await response.json().catch(() => ({}));
    throw new Error(typeof detail === "string" ? detail : "Could not create this blend. Check the masters and try again.");
  }
  return binary ? response.blob() : response.json();
}

function openStudio() {
  const dialog = document.createElement("dialog");
  dialog.className = "sb-studio";
  dialog.setAttribute("aria-labelledby","blend-title");
  dialog.innerHTML = `
    <header><div><small>STAR PARTY &nbsp; / &nbsp; LIBRARY</small><h1 id="blend-title">Blend &amp; Integrate</h1></div>
      <select aria-label="Stack" id="stack"></select>
      <select aria-label="Master source" id="scope"><option value="personal">Personal</option><option value="group">Party</option></select>
      <button id="close">Close</button></header>
    <main>
      <section><h2>Filter masters</h2><div id="rows"></div><button id="refresh">Refresh masters</button><button id="latest" hidden>Open last save</button></section>
      <section class="stage">
        <div class="bar"><h2>Preview</h2><button id="before">Before</button><button id="after">After</button><button hidden id="featured">Featured</button></div>
        <div class="frame"><img hidden alt="Stack preview"><span hidden id="busy" aria-label="Rendering"></span></div>
        <div role="status"></div>
        <div class="bar"><button id="save" disabled>Save result</button><button id="fits" disabled>Download FITS</button><button id="jpg" disabled>Download JPG</button></div>
        <button id="feature" hidden>Set as party featured image</button>
      </section>
      <section><h2>Preset</h2><div id="presets"></div><div id="controls"></div>
        <p>Saving creates a separate FITS and JPG. Filter masters stay unchanged.</p></section>
    </main>`;
  document.body.append(dialog);
  const $ = selector => dialog.querySelector(selector);
  const stack = $("#stack"), scope = $("#scope"), controls = $("#controls"), img = $("img");
  let generation = 0, timer, config, status, product, urls = {};
  const message = text => $("[role=status]").textContent = text;
  function error(e) {
    $("#busy").hidden = true;
    message(e instanceof TypeError ? "Could not reach the server. Check your connection and retry." : e.message);
  }
  function clearImages() {
    Object.values(urls).forEach(url => URL.revokeObjectURL(url));
    urls = {};
    img.hidden = true;
    img.removeAttribute("src");
  }
  function invalidate() {
    clearTimeout(timer);
    product = null;
    for (const id of ["save","fits","jpg","feature","before","after"]) $("#" + id).disabled = true;
    return ++generation;
  }
  dialog.onclose = () => { invalidate(); clearImages(); dialog.remove(); };
  $("#close").onclick = () => dialog.close();
  dialog.showModal();

  function show(view) {
    img.src = urls[view];
    img.hidden = false;
    img.alt = view + " preview";
    for (const id of ["before","after","featured"]) $("#" + id).setAttribute("aria-pressed", id === view);
  }
  for (const id of ["before","after"]) $("#" + id).onclick = () => show(id);
  $("#featured").onclick = async () => {
    const rev = generation;
    try {
      const blob = await request(stack.value + "/studio/featured/preview", null, true);
      if (rev !== generation) return;
      if (urls.featured) URL.revokeObjectURL(urls.featured);
      urls.featured = URL.createObjectURL(blob);
      show("featured");
    } catch(e) { if (rev === generation) error(e); }
  };

  async function preview(path, rev) {
    const blobs = await Promise.all(["before","preview"].map(k => request(path + "/" + k, null, true)));
    if (rev !== generation) return;
    clearImages();
    product = path;
    urls.before = URL.createObjectURL(blobs[0]);
    urls.after = URL.createObjectURL(blobs[1]);
    show("after");
    $("#busy").hidden = true;
    for (const id of ["save","fits","jpg","feature","before","after"]) $("#" + id).disabled = false;
  }
  $("#latest").onclick = async () => {
    const rev = invalidate();
    $("#busy").hidden = false;
    try {
      await preview(stack.value + "/studio/" + status.latest[scope.value], rev);
      if (rev !== generation) return;
      $("#save").disabled = true;
      message("Last saved result · Adjust a control to return to live preview.");
    } catch(e) { if (rev === generation) error(e); }
  };
  function queue() {
    const rev = invalidate();
    $("#busy").hidden = false;
    message("Preparing preview…");
    timer = setTimeout(async () => {
      const root = stack.value;
      try {
        const result = await request(root + "/" + config.path, payload(config, scope.value));
        if (rev !== generation) return;
        const path = root + "/studio/" + result.key;
        await preview(path, rev);
        if (rev !== generation) return;
        message(result.recipe ? "Auto · " + result.recipe : "Preview ready");
        if (result.candidates) {
          const variants = $("#variants");
          variants.replaceChildren(...result.candidates.map((c,i) => new Option(c.label,i)));
          variants.value = result.picked;
          variants.hidden = false;
        }
      } catch(e) { if (rev === generation) { clearImages(); error(e); } }
    }, 500);
  }
  for (const action of ["save","feature"]) {
    $("#" + action).onclick = async () => {
      const rev = generation;
      try {
        await request(product + "/" + action, {});
        if (rev !== generation) return;
        $("#save").disabled = true;
        status.latest[scope.value] = product.split("/").pop();
        $("#latest").hidden = false;
        if (action === "feature") { status.featured = true; $("#featured").hidden = false; }
        message(action === "save" ? "FITS and JPG saved." : "Party featured image updated.");
      } catch(e) { if (rev === generation) error(e); }
    };
  }
  for (const ext of ["fits","jpg"]) {
    $("#" + ext).onclick = async () => {
      try {
        const link = document.createElement("a");
        link.download = "blend-" + product.split("/").pop() + "." + ext;
        link.href = ext === "jpg" ? urls.after : URL.createObjectURL(await request(product + "/fits", null, true));
        link.click();
        if (ext === "fits") setTimeout(() => URL.revokeObjectURL(link.href), 60000);
      } catch(e) { error(e); }
    };
  }

  function slider(title, obj, key) {
    const label = document.createElement("label");
    const range = document.createElement("input");
    const value = document.createElement("output");
    Object.assign(range, {type:"range", min:0, max:100, value:Math.round(obj[key]*100)});
    value.textContent = range.value + "%";
    range.oninput = () => {
      obj[key] = range.valueAsNumber / 100;
      value.textContent = range.value + "%";
      queue();
    };
    label.append(title, value, range);
    controls.append(label);
  }
  function line(step, index) {
    const row = document.createElement("div");
    row.className = "bar";
    for (const [key, options] of [["source",["Ha","OIII","SII"]],["target",["R","G","B","L"]]]) {
      const select = document.createElement("select");
      select.setAttribute("aria-label", "Blend " + index + " " + key);
      for (const name of options) select.add(new Option(name,name));
      select.value = step[key];
      select.onchange = () => { step[key] = select.value; queue(); };
      if (key === "target") row.append("→");
      row.append(select);
    }
    controls.append(row);
    slider("Blend " + index + " strength", step, "strength");
  }
  function choose(name) {
    config = recipe(name);
    const b = config.body;
    for (const btn of $("#presets").children) btn.setAttribute("aria-pressed",btn.textContent === name);
    controls.replaceChildren();
    if (config.path === "auto") {
      controls.innerHTML = '<label>Target (optional)<input placeholder="Detect automatically"></label><select hidden id="variants" aria-label="Auto variant"></select>';
      $("input").oninput = e => { b.target = e.target.value.trim() || null; delete b.pick; queue(); };
      $("#variants").onchange = e => { b.pick = Number(e.target.value); queue(); };
    }
    if (config.path === "blend") {
      line(b,1);
      if (b.second) line(b.second,2);
    }
    if (name === "HOO") slider("Ha → G (up to 60%)", b, "ha_in_green");
    if (b.weights) {
      const labels = name === "SHO" ? ["SII → Red","Ha → Green","OIII → Blue"] : ["Red","Green","Blue"];
      labels.forEach((title,i) => slider(title,b.weights,i));
    }
    if (b.luminance) slider("Luminance",b,"strength");
    queue();
  }
  for (const name of presets) {
    const btn = document.createElement("button");
    btn.textContent = name;
    btn.onclick = () => choose(name);
    $("#presets").append(btn);
  }
  function display() {
    const group = scope.value === "group";
    $("#latest").hidden = !status.latest[scope.value];
    $("#feature").hidden = !group || !status.officer;
    $("#featured").hidden = !group || !status.featured;
    const rows = $("#rows");
    rows.replaceChildren();
    for (const ch of ["L","R","G","B","Ha","OIII","SII","color"]) {
      const m = (group || !status.party ? status.group.find(m => m.channel === ch) : status.personal[ch]) || {};
      const row = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = ch === "color" ? "OSC" : ch;
      row.setAttribute("aria-disabled", !m.has_master);
      const seconds = Math.round(m.exposure_s ?? m.minutes * 60);
      const duration = Math.floor(seconds/60) + "m " + seconds%60 + "s";
      row.append(title, m.has_master ? m.subs + " subs · " + duration : m.subs ? "Awaiting integration" : "No accepted subs");
      rows.append(row);
    }
    clearImages();
    choose("Auto");
  }
  async function load(refresh = false) {
    const rev = invalidate();
    clearImages();
    $("#rows").replaceChildren();
    $("#busy").hidden = false;
    $("#latest").hidden = $("#featured").hidden = $("#feature").hidden = true;
    scope.disabled = true;
    $("#presets").inert = controls.inert = true;
    message("Loading masters…");
    try {
      const data = await request(stack.value + "/studio");
      if (rev !== generation) return;
      status = data;
      scope.disabled = !data.party;
      if (refresh !== true) scope.value = data.party ? "group" : "personal";
      $("#presets").inert = controls.inert = false;
      display();
    } catch(e) { if (rev === generation) error(e); }
  }
  stack.onchange = load;
  scope.onchange = display;
  $("#refresh").onclick = () => load(true);
  scope.disabled = $("#refresh").disabled = true;
  $("#presets").inert = true;
  invalidate();
  request("?studio=true").then(({stacks}) => {
    if (!dialog.open) return;
    for (const s of stacks) {
      stack.add(new Option(s.name + (s.party_id ? " · Party " + s.party_id : ""), "/" + s.id));
    }
    if (stack.length) { $("#refresh").disabled = false; load(); }
    else message("Join a stack or create one to start blending.");
  }).catch(error);
}
