"use strict";

const { UPDATE_CSS, PUBLISHER } = require("./ui");

function rendererScript() {
  return `(() => {
    if (window.__starpartyUpdateUi) return;
    window.__starpartyUpdateUi = true;
    const api = window.starparty;
    if (!api || !api.getUpdateState) return;
    const style = document.createElement("style");
    style.id = "sp-update-style";
    style.textContent = ${JSON.stringify(UPDATE_CSS)};
    document.documentElement.appendChild(style);

    const banner = document.createElement("div");
    banner.id = "sp-update-banner";
    banner.setAttribute("role", "status");
    banner.innerHTML = '<span class="sp-update-copy"></span><button type="button" class="sp-update-apply">Restart to apply</button><button type="button" class="sp-update-later">Later</button>';
    document.documentElement.appendChild(banner);
    const copy = banner.querySelector(".sp-update-copy");
    banner.querySelector(".sp-update-apply").onclick = () => api.applyUpdate();
    banner.querySelector(".sp-update-later").onclick = () => { banner.dataset.show = "0"; };

    function paintBanner(state) {
      const text = (state && state.banner) || "";
      copy.textContent = text;
      banner.dataset.show = text ? "1" : "0";
    }

    function settingsRoot() {
      return document.querySelector("[data-testid=starboard-settings], .sb-settings, [data-testid=phone-settings]");
    }

    function paintSettings(state) {
      const root = settingsRoot();
      if (!root) {
        const old = document.getElementById("sp-update-settings");
        if (old) old.remove();
        return;
      }
      let box = document.getElementById("sp-update-settings");
      if (!box) {
        box = document.createElement("section");
        box.id = "sp-update-settings";
        box.setAttribute("data-testid", "settings-updates");
        root.appendChild(box);
      }
      const version = (state && state.currentVersion) || "";
      const latest = (state && state.latestVersion) || "";
      const status = (state && state.status) || "idle";
      const auto = !state || state.autoDownloadInstall !== false;
      let line = "Star Party " + version;
      if (status === "checking") line = "Checking for updates…";
      else if (status === "downloading") {
        const pct = state.progress && state.progress.ratio ? Math.round(state.progress.ratio * 100) : 0;
        line = "Downloading update… " + pct + "%";
      } else if (status === "offline") line = "Could not reach the update server. Star Party will try again later.";
      else if (status === "error") line = state.error || "Could not check for updates.";
      else if (status === "current") line = "Star Party " + version + " is up to date.";
      else if (state && state.available) line = "Update v" + latest + " is ready.";
      box.innerHTML = '<h2>Updates</h2>'
        + '<div class="sp-update-row"><div><strong>Check for Updates</strong><p>Looks up the signed Star Party release manifest.</p></div>'
        + '<div class="sp-update-actions"><button type="button" class="sp-update-check" data-testid="settings-check-updates">Check for Updates</button>'
        + (state && state.available ? '<button type="button" class="sp-update-primary sp-update-now" data-testid="settings-update-now">Update now</button>' : "")
        + '</div></div>'
        + '<div class="sp-update-row"><div><strong>Auto-download & install updates</strong><p>On by default. A live stacking session still waits for Restart to apply.</p></div>'
        + '<div class="sp-update-actions"><button type="button" class="sp-update-toggle" data-testid="settings-auto-updates" aria-pressed="' + (auto ? "true" : "false") + '">' + (auto ? "On" : "Off") + '</button></div></div>'
        + '<p class="sp-update-status" data-testid="settings-update-status">' + line + '</p>'
        + '<p class="sp-update-about" data-testid="settings-update-about">'
        + ${JSON.stringify(PUBLISHER.company)} + '<br>'
        + ${JSON.stringify(PUBLISHER.copyright)} + '<br>'
        + ${JSON.stringify(PUBLISHER.website)} + '<br>'
        + ${JSON.stringify(PUBLISHER.email)}
        + '</p>';
      box.querySelector(".sp-update-check").onclick = () => api.checkForUpdates();
      const nowBtn = box.querySelector(".sp-update-now");
      if (nowBtn) nowBtn.onclick = () => api.applyUpdate();
      box.querySelector(".sp-update-toggle").onclick = () => api.setUpdateSettings({ autoDownloadInstall: !auto });
    }

    async function refresh() {
      const state = await api.getUpdateState();
      paintBanner(state);
      paintSettings(state);
    }

    if (api.onUpdateState) api.onUpdateState((state) => { paintBanner(state); paintSettings(state); });
    const obs = new MutationObserver(() => paintSettings(window.__starpartyUpdateState || {}));
    obs.observe(document.documentElement, { childList: true, subtree: true });
    refresh().catch(() => {});
  })();`;
}

module.exports = { rendererScript };
