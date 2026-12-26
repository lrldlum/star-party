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
});
