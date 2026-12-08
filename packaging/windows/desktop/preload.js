"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("starparty", {
  setNight(on) {
    ipcRenderer.send("starparty-night", !!on);
  },
  windowControl(action) {
    ipcRenderer.send("starparty-window", String(action || ""));
  },
});

if (process.platform === "win32") {
  const add = () => {
    if (!document.documentElement) return;
    document.documentElement.classList.add("native-caption", "electron");
    if (document.getElementById("sp-electron-caption")) return;
    // Windows draws Min/Max/Close over the top-right 138x32 of the window. Give every page 32 px of top clearance.
    const st = document.createElement("style");
    st.id = "sp-electron-caption";
    st.textContent = "html.electron body{padding-top:32px !important;box-sizing:border-box !important}" +
      "html.electron #sp-nav{top:40px !important}" +
      "html.electron #starparty-sidebar{top:32px !important}";
    (document.head || document.documentElement).appendChild(st);
  };
  add();
  window.addEventListener("DOMContentLoaded", add);
}
