"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("starparty", {
  ...(process.platform === "win32" ? {
    chooseCalibration: (folder) => ipcRenderer.invoke("sp-calibration-choose", folder === true),
    readCalibration: (id, offset) => ipcRenderer.invoke("sp-calibration-read", id, offset),
    releaseCalibration: () => ipcRenderer.invoke("sp-calibration-release"),
  } : {}),
  setNight(on) {
    ipcRenderer.send("starparty-night", !!on);
  },
  windowControl(action) {
    ipcRenderer.send("starparty-window", String(action || ""));
  },
});

if (process.platform === "win32") {
  window.addEventListener("DOMContentLoaded", () => {
    const root = document.documentElement;
    root.classList.add("native-caption");
    if (document.querySelector('meta[name="starparty-desktop"]')) {
      const syncNight = () => ipcRenderer.send("starparty-night", root.classList.contains("night"));
      new MutationObserver(syncNight).observe(root, { attributes: true, attributeFilter: ["class"] });
      syncNight();
      if (location.protocol === "http:" && location.hostname === "127.0.0.1") {
        const script = document.createElement("script");
        script.src = "/host/js/windows-equipment.js";
        document.head.append(script);
      }
    }
  });
}
