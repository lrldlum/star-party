"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("starparty", {
  openTcp: (host, port) => ipcRenderer.invoke("sp-tcp-open", { host, port }),
  writeTcp: (id, bytes) => ipcRenderer.send("sp-tcp-write", { id, bytes }),
  closeTcp: (id) => ipcRenderer.send("sp-tcp-close", { id }),
  onTcp: (cb) => {
    const fn = (_event, msg) => cb(msg);
    ipcRenderer.on("sp-tcp", fn);
    return () => ipcRenderer.removeListener("sp-tcp", fn);
  },
  splashDismiss(reason) {
    ipcRenderer.send("starparty-splash-dismiss", String(reason || "skip"));
  },
});
