/* The installed Windows window uses the desktop listener for read-only ASIAIR checks. */
(() => {
  "use strict";

  const base = "/host/api/windows-equipment";
  const modes = "In Station mode, put this PC and the ASIAIR on the same local network. In Hotspot mode, join the ASIAIR_ Wi-Fi.";
  const messages = {
    invalid: "Enter an IPv4 address or a device name such as asiair.local. The supported port is 445.",
    no_network: "Windows could not find an active Wi-Fi or Ethernet connection. " + modes,
    wrong_network: "That address is outside the local network or could not be resolved. Check the address in the ASIAIR phone app. " + modes,
    not_found: "No ASIAIR answered. Check that it is powered on, or enter the address shown in the ASIAIR phone app. " + modes,
    shares: "The device answered, but its ASIAIR storage could not be opened. Check the storage shown in the ASIAIR app.",
    firewall: "Windows Firewall is blocking some ASIAIR traffic. Allow Star Party on your local network and try again.",
    managed: "An administrator or an app-wide Windows Firewall rule is blocking ASIAIR traffic. Ask your Windows administrator to review the rule.",
  };

  async function api(path, body) {
    const init = { cache: "no-store" };
    if (body !== undefined) {
      init.method = "POST";
      init.headers = { "Content-Type": "application/json" };
      init.body = JSON.stringify(body);
    }
    const response = await fetch(base + path, init);
    if (!response.ok) throw new Error("Equipment service unavailable");
    return response.json();
  }

  function panel() {
    const section = document.createElement("section");
    section.className = "sp-equipment";
    section.setAttribute("aria-labelledby", "sp-equipment-title");
    section.innerHTML = `
      <header><h1 id="sp-equipment-title">ASIAIR</h1><span data-status role="status">Disconnected</span></header>
      <div class="sp-equipment-card">
        <button type="button" data-find>Find my ASIAIR</button>
        <ul data-devices aria-label="Found ASIAIR devices"></ul>
        <form>
          <label for="sp-equipment-address">ASIAIR address</label>
          <div class="sp-equipment-row">
            <input id="sp-equipment-address" autocomplete="off" spellcheck="false" maxlength="260" placeholder="asiair.local" required>
            <button type="submit">Connect</button>
          </div>
        </form>
        <p data-message role="status"></p>
        <button type="button" data-fix hidden>Allow through Windows Firewall</button>
      </div>`;

    const find = section.querySelector("[data-find]");
    const form = section.querySelector("form");
    const address = form.querySelector("input");
    address.value = new URLSearchParams(location.search).get("host") || "";
    const devices = section.querySelector("[data-devices]");
    const pill = section.querySelector("[data-status]");
    const message = section.querySelector("[data-message]");
    const fix = section.querySelector("[data-fix]");
    let busy = false;
    let remembered = "";
    let generation = 0;
    let checking = false;
    let connected = false;

    function status(label, online = false) {
      pill.textContent = label;
      pill.dataset.online = String(online);
    }

    function notify(text, canFix = false) {
      message.textContent = text;
      fix.hidden = !canFix;
    }

    async function report(error, current) {
      notify(messages[error] || messages.not_found);
      if (error !== "not_found" && error !== "shares") return;
      const firewall = await api("/firewall").catch(() => ({}));
      if (generation === current && firewall.error && messages[firewall.error]) {
        notify(messages[firewall.error], firewall.error === "firewall");
      }
    }

    async function action(run) {
      if (busy) return;
      busy = true;
      generation++;
      section.querySelectorAll("button").forEach((button) => { button.disabled = true; });
      notify("");
      try {
        await run(generation);
      } catch {
        status(connected ? "Connected" : "Disconnected", connected);
        notify("Star Party could not check the ASIAIR. Try again.");
      } finally {
        section.querySelectorAll("button").forEach((button) => { button.disabled = false; });
        busy = false;
      }
    }

    function connect(value) {
      return action(async (current) => {
        status("Connecting…");
        const result = await api("/connect", { address: value });
        if (!result.host) {
          status(connected ? "Connected" : "Disconnected", connected);
          void report(result.error, current);
          return;
        }
        remembered = result.host;
        connected = true;
        address.value = result.host;
        status("Connected", true);
        notify("Connected to " + result.host + ".");
      });
    }

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      void connect(address.value);
    });

    find.addEventListener("click", () => action(async (current) => {
      devices.replaceChildren();
      status("Searching…");
      const result = await api("/discover", {});
      status(connected ? "Connected" : "Disconnected", connected);
      if (!result.devices?.length) {
        void report(result.error, current);
        return;
      }
      for (const device of result.devices) {
        const row = document.createElement("li");
        const label = document.createElement("span");
        label.textContent = device.name + " · " + device.host;
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = "Connect";
        button.setAttribute("aria-label", "Connect to " + device.host);
        button.addEventListener("click", () => connect(device.host));
        row.append(label, button);
        devices.append(row);
      }
    }));

    fix.addEventListener("click", () => action(async () => {
      notify("Approve the Windows permission prompt to update the firewall.");
      const result = await api("/firewall", {});
      notify(result.ok ? "Firewall rules updated. Select Find my ASIAIR to try again."
        : "Windows could not update the firewall. Administrator approval is required.", !result.ok);
    }));

    async function refresh() {
      if (!remembered || busy || checking || !section.isConnected || document.hidden) return;
      checking = true;
      const current = generation;
      try {
        const result = await api("/status");
        if (generation !== current) return;
        const wasConnected = connected;
        connected = result.host === remembered;
        status(connected ? "Connected" : "Disconnected", connected);
        if (wasConnected && !connected) notify("The ASIAIR stopped responding. Check its power and network. " + modes);
        if (!wasConnected && connected) notify("Connected to " + remembered + ".");
      } catch {
        if (generation === current) {
          connected = false;
          status("Disconnected");
        }
      } finally {
        checking = false;
      }
    }

    api("").then(({ device }) => {
      if (!device || generation !== 0) return;
      remembered = device.host;
      if (!address.value) address.value = device.host;
      void refresh();
    }).catch(() => {});
    return { section, refresh };
  }

  let view;
  let wizard;
  let routeTitle;
  let timer;
  function sync() {
    // The sidebar enters /asiair without a party. Party upload links keep the
    // original wizard, including its own connection and transfer state.
    const isEquipment = /^\/asiair\/?$/.test(location.pathname) && !new URLSearchParams(location.search).has("party");
    const frame = isEquipment && document.querySelector('[data-testid="v5-frame"]');
    const content = frame?.firstElementChild;
    if (content === wizard) return;
    if (routeTitle?.isConnected && routeTitle.textContent === "My Equipment") {
      routeTitle.textContent = "Upload from ASIAIR";
    }
    routeTitle = null;
    if (wizard) wizard.classList.remove("sp-equipment-wizard");
    if (view) view.section.remove();
    clearInterval(timer);
    wizard = content;
    if (!wizard) return;
    wizard.classList.add("sp-equipment-wizard");
    routeTitle = Array.from(document.querySelectorAll("h1")).find((heading) => heading.textContent === "Upload from ASIAIR");
    if (routeTitle) routeTitle.textContent = "My Equipment";
    view ||= panel();
    frame.append(view.section);
    void view.refresh();
    timer = setInterval(view.refresh, 8000);
  }

  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = "/host/css/windows-equipment.css";
  document.head.append(style);
  new MutationObserver(sync).observe(document.body, { childList: true, subtree: true });
  window.addEventListener("popstate", sync);
  sync();
})();
