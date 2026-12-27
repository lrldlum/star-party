"use strict";

// Renderer snippets injected by the desktop preload. Apple Music direction:
// compact pills, hairline rows, no boxy cards, red-night-mode tokens.

const { PUBLISHER } = require("./publisher");

const UPDATE_CSS = `
#sp-update-banner{position:fixed;top:40px;left:50%;transform:translateX(-50%);z-index:2147483000;
  display:none;align-items:center;gap:10px;max-width:min(560px,calc(100vw - 32px));
  padding:8px 10px 8px 14px;border-radius:999px;border:1px solid rgba(255,255,255,.14);
  background:rgba(16,24,39,.72);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);
  color:#EEF3F8;font:600 13px/1.3 Inter,system-ui,sans-serif;box-shadow:0 8px 28px rgba(0,0,0,.28)}
#sp-update-banner[data-show="1"]{display:flex}
#sp-update-banner .sp-update-copy{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#sp-update-banner button{appearance:none;border:0;border-radius:999px;padding:6px 12px;cursor:pointer;
  font:650 12px/1 Inter,system-ui,sans-serif;background:#22D3D8;color:#07111B}
#sp-update-banner button.sp-update-later{background:transparent;color:#c5d0de;padding:6px 8px}
#sp-update-settings{margin:20px 0 0;padding:0;border:0;background:transparent}
#sp-update-settings h2{margin:0 0 8px;font:650 13px/1.3 Inter,system-ui,sans-serif;letter-spacing:.04em;
  text-transform:uppercase;color:var(--sb-muted,#c5d0de)}
#sp-update-settings .sp-update-row{display:flex;align-items:center;justify-content:space-between;gap:16px;
  min-height:44px;padding:10px 0;border-top:1px solid var(--sb-border,#304257)}
#sp-update-settings .sp-update-row:last-child{border-bottom:1px solid var(--sb-border,#304257)}
#sp-update-settings .sp-update-row p{margin:4px 0 0;color:var(--sb-muted,#c5d0de);font-size:13px}
#sp-update-settings .sp-update-actions{display:flex;gap:8px;flex:none}
#sp-update-settings button{appearance:none;border:1px solid var(--sb-border,#304257);border-radius:999px;
  min-height:32px;padding:0 14px;background:transparent;color:var(--sb-text,#f2f6fc);
  font:650 13px/1 Inter,system-ui,sans-serif;cursor:pointer}
#sp-update-settings button.sp-update-primary{background:var(--sb-primary,#22D3D8);border-color:transparent;color:var(--sb-on-primary,#07111B)}
#sp-update-settings .sp-update-status{margin:8px 0 0;color:var(--sb-muted,#c5d0de);font-size:13px}
#sp-update-settings .sp-update-about{margin:10px 0 0;color:var(--sb-muted,#c5d0de);font-size:12px;line-height:1.45}
#sp-update-settings .sp-update-about a{color:inherit}
html.night #sp-update-banner{background:rgba(16,0,0,.78);border-color:#780000;color:#ff0000}
html.night #sp-update-banner button{background:#ff0000;color:#100000}
html.night #sp-update-banner button.sp-update-later{background:transparent;color:#fa0000}
html.night #sp-update-settings .sp-update-row{border-color:#780000}
html.night #sp-update-settings button{border-color:#780000;color:#ff0000}
html.night #sp-update-settings button.sp-update-primary{background:#ff0000;color:#100000}
html.night #sp-update-settings .sp-update-about{color:#fa0000}
`;

function bannerText(state) {
  if (!state) return "";
  if (state.install && state.install.banner) return state.install.banner;
  if (state.available && state.latestVersion) {
    return "Update v" + state.latestVersion + " ready — Restart to apply";
  }
  return "";
}

module.exports = { UPDATE_CSS, bannerText, PUBLISHER };
