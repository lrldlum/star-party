"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("starparty", {
  chooseCalibration: (folder) => ipcRenderer.invoke("sp-calibration-choose", folder === true),
  readCalibration: (id, offset) => ipcRenderer.invoke("sp-calibration-read", id, offset),
  releaseCalibration: () => ipcRenderer.invoke("sp-calibration-release"),
  setNight(on) {
    ipcRenderer.send("starparty-night", !!on);
  },
  windowControl(action) {
    ipcRenderer.send("starparty-window", String(action || ""));
  },
  checkForUpdates() {
    return ipcRenderer.invoke("starparty-update-check");
  },
  applyUpdate() {
    return ipcRenderer.invoke("starparty-update-apply");
  },
  getUpdateState() {
    return ipcRenderer.invoke("starparty-update-state");
  },
  setUpdateSettings(patch) {
    return ipcRenderer.invoke("starparty-update-settings", patch || {});
  },
  onUpdateState(cb) {
    const fn = (_event, state) => cb(state);
    ipcRenderer.on("starparty-update-state", fn);
    return () => ipcRenderer.removeListener("starparty-update-state", fn);
  },
  splashDismiss(reason) {
    ipcRenderer.send("starparty-splash-dismiss", String(reason || "skip"));
  },
});
