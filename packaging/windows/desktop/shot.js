"use strict";

const { app, BrowserWindow, session } = require("electron");
const fs = require("fs");
const path = require("path");

app.commandLine.appendSwitch("no-sandbox");
app.disableHardwareAcceleration();

const OUT = process.env.STARPARTY_SHOT_DIR || path.join(__dirname, "shots");
const BASE = process.env.STARPARTY_SHOT_BASE || "http://127.0.0.1:8765";
function parseRoutes(raw) {
  return raw.split(",").map((item) => {
    const cut = item.indexOf(":");
    return [item.slice(0, cut), item.slice(cut + 1)];
  });
}
const ROUTES = parseRoutes(process.env.STARPARTY_SHOT_ROUTES || "live:/party/1,masters:/master?party=1,party:/party,rig:/profile");

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function shoot(win, name) {
  await sleep(4500);
  const image = await win.capturePage();
  const file = path.join(OUT, name + ".png");
  fs.writeFileSync(file, image.toPNG());
  process.stdout.write("shot " + file + "\n");
}

app.whenReady().then(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const win = new BrowserWindow({
    width: 1280,
    height: 800,
    title: "Star Party",
    icon: path.join(__dirname, "starparty_app_icon.png"),
    backgroundColor: "#04080E",
    autoHideMenuBar: true,
    frame: true,
    show: true,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: false },
  });
  win.setMenuBarVisibility(false);
  win.removeMenu();
  win.on("page-title-updated", (event) => {
    event.preventDefault();
    win.setTitle("Star Party");
  });
  win.webContents.on("console-message", (_e, _level, message) => {
    if (message && !/Download the React DevTools/.test(message)) process.stdout.write("console " + message.slice(0, 240) + "\n");
  });
  session.defaultSession.webRequest.onBeforeSendHeaders({ urls: [BASE + "/*"] }, (details, callback) => {
    details.requestHeaders["X-StarParty-Desktop"] = "1";
    callback({ requestHeaders: details.requestHeaders });
  });
  for (const [name, route] of ROUTES) {
    await win.loadURL(BASE + route);
    win.setTitle("Star Party");
    await shoot(win, "desktop-" + name);
  }
  win.setContentSize(390, 844);
  for (const [name, route] of ROUTES) {
    await win.loadURL(BASE + route);
    await shoot(win, "phone-" + name);
  }
  app.quit();
});
