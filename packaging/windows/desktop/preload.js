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
  window.addEventListener("DOMContentLoaded", () => {
    document.documentElement.classList.add("native-caption");
  });
}
