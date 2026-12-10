function previewUrl(stack) {
  const raw = stack?.preview_url;
  if (!raw || /[?&](v|version)=/.test(raw)) return raw || "";
  // Preserve the preview capability token while versioning old preview URLs.
  const separator = raw.includes("?") ? "&" : "?";
  return `${raw}${separator}sv=${encodeURIComponent(stack.stack_version ?? 0)}`;
}

function masterKey({rig, filter, channel}) {
  return new URLSearchParams({rig, filter, channel}).toString();
}

export function mountPartyViews(doc, request = fetch) {
  const controls = doc.getElementById("party-views");
  const buttons = [...controls.querySelectorAll("[data-view]")];
  const picker = doc.getElementById("personal-master");
  const image = doc.getElementById("after");
  const before = doc.getElementById("before");
  const clip = doc.getElementById("before-clip");
  const slider = doc.getElementById("slider");
  const status = doc.getElementById("view-status");
  let stack = null;
  let allowed = false;
  let view = "global";
  let selected = "";
  let personal = null;

  function setSource(element, url) {
    if (!url) element.removeAttribute("src");
    else if (element.getAttribute("src") !== url) element.src = url;
  }

  function message(text) {
    status.hidden = !text;
    if (status.textContent !== text) status.textContent = text;
  }

  function base() {
    return `/api/stacks/${encodeURIComponent(stack.engine_stack_id)}/views`;
  }

  function showPersonal() {
    const options = personal.data.masters.map((master) => {
      const option = doc.createElement("option");
      option.value = masterKey(master);
      option.textContent = `${master.rig} · ${master.filter}`;
      return option;
    });
    if (!options.some((option) => option.value === selected)) selected = options[0]?.value || "";
    picker.replaceChildren(...options);
    picker.hidden = !options.length;
    picker.value = selected;
    if (!personal.data.fallback && !selected) {
      setSource(image, "");
      message("Your first accepted subs will appear here.");
      return;
    }
    message("");
    setSource(image, `${base()}/personal?format=png&v=${stack.stack_version ?? 0}&${selected}`);
  }

  async function render() {
    controls.hidden = !allowed;
    for (const button of buttons) {
      const pressed = button.dataset.view === view;
      button.setAttribute("aria-pressed", String(pressed));
      button.classList.toggle("ghost", !pressed);
    }
    picker.hidden = true;
    message("");
    const comparison = view === "global" && stack?.before_url;
    clip.hidden = slider.hidden = !comparison;
    setSource(before, comparison);
    image.alt = {global: "Current master", personal: "Personal master", coverage: "Member coverage map"}[view];
    if (view === "global") {
      setSource(image, previewUrl(stack));
      return;
    }
    const version = stack.stack_version ?? 0;
    if (view === "coverage") {
      setSource(image, `${base()}/coverage?v=${version}`);
      return;
    }
    const url = `${base()}/personal?v=${version}`;
    if (personal?.url === url) {
      if (personal.data) showPersonal();
      return;
    }
    const pending = {url};
    personal = pending;
    try {
      const response = await request(url);
      if (!response.ok) throw new Error("Personal view unavailable");
      const data = await response.json();
      if (personal !== pending || view !== "personal") return;
      pending.data = data;
      showPersonal();
    } catch (_) {
      if (personal !== pending || view !== "personal") return;
      personal = null;
      setSource(image, "");
      message("Personal view is unavailable.");
    }
  }

  for (const button of buttons) {
    button.onclick = () => {
      if (!allowed || view === button.dataset.view) return;
      view = button.dataset.view;
      personal = null;
      setSource(image, "");
      return render();
    };
  }
  picker.onchange = () => {
    selected = picker.value;
    showPersonal();
  };
  image.addEventListener("error", () => {
    if (view === "global") return;
    setSource(image, "");
    message(view === "coverage" ? "Coverage is unavailable." : "Personal master is unavailable.");
  });
  image.addEventListener("load", () => message(""));

  return {
    update(nextStack, isMember) {
      allowed = Boolean(isMember && nextStack?.engine_stack_id);
      if (!allowed || nextStack?.engine_stack_id !== stack?.engine_stack_id) {
        view = "global";
        selected = "";
        personal = null;
      }
      stack = nextStack;
      return render();
    },
  };
}
