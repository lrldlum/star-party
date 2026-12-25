"use strict";

const { randomUUID } = require("node:crypto");
const fs = require("node:fs/promises");
const path = require("node:path");

const extensions = ["fit", "fits", "fts", "xisf", "tif", "tiff"];
const reserved = new Set(["windows", "system32", "syswow64", "program files", "program files (x86)",
  "programdata", "appdata", "system volume information", "$recycle.bin"]);

function admissible(file) {
  const root = path.parse(file).root;
  return /^[A-Z]:\\$/i.test(root) && file.slice(root.length).split(path.sep).every((part) =>
    part && part.trim() === part && !part.startsWith(".") && !part.endsWith(".") &&
    !part.includes(":") && !reserved.has(part.toLowerCase()));
}

function bindCalibrationPicker(ipcMain, dialog, window, origin) {
  const files = new Map();
  let picking = false;
  const trusted = (event) => event.sender === window.webContents && event.senderFrame?.parent === null &&
    event.senderFrame.url.startsWith(origin + "/");
  const invalid = () => ({ status: 422, error: "Choose calibration files inside your selected folder, outside Windows system folders." });
  for (const name of ["choose", "read", "release"]) ipcMain.removeHandler("sp-calibration-" + name);
  ipcMain.handle("sp-calibration-choose", async (event, folder) => {
    if (!trusted(event) || picking || process.platform !== "win32") return invalid();
    picking = true;
    try {
      const result = await dialog.showOpenDialog(window, folder
        ? { title: "Choose calibration folder", properties: ["openDirectory"] }
        : { title: "Choose calibration frames", properties: ["openFile", "multiSelections"],
            filters: [{ name: "Calibration frames", extensions }] });
      if (result.canceled) return { files: [] };
      const root = folder ? await fs.realpath(result.filePaths[0]) : null;
      if (root && (!admissible(result.filePaths[0]) || !admissible(root))) return invalid();
      const picked = root ? (await fs.readdir(root, { withFileTypes: true }))
        .filter((entry) => entry.isFile() && extensions.includes(path.extname(entry.name).slice(1).toLowerCase()))
        .map((entry) => path.join(root, entry.name)).sort() : result.filePaths;
      if (!picked.length || picked.length > 32) return { status: 422, error: "Choose 1–32 calibration files. Folder selection includes files directly inside that folder." };
      const next = new Map();
      for (const file of picked) {
        const real = await fs.realpath(file);
        if (!admissible(file) || !admissible(real) || real.toLowerCase() !== file.toLowerCase() ||
            (root && path.dirname(real).toLowerCase() !== root.toLowerCase()) ||
            !extensions.includes(path.extname(real).slice(1).toLowerCase())) return invalid();
        const stat = await fs.stat(real);
        if (!stat.isFile() || stat.size <= 0 || stat.size > 128 * 1024 * 1024) {
          return { status: 422, error: "Choose files between 1 byte and 128 MiB." };
        }
        next.set(randomUUID(), { real, stat });
      }
      files.clear();
      for (const [id, record] of next) files.set(id, record);
      return { files: [...files].map(([id, { real, stat }]) => ({ id, name: path.basename(real), size: stat.size })) };
    } catch {
      return { status: 422, error: "Could not open the selected calibration files." };
    } finally {
      picking = false;
    }
  });
  ipcMain.handle("sp-calibration-read", async (event, id, offset) => {
    const record = trusted(event) && files.get(id);
    if (!record || !Number.isSafeInteger(offset) || offset < 0 || offset >= record.stat.size) return invalid();
    try {
      const handle = await fs.open(record.real, "r");
      try {
        const stat = await handle.stat();
        const real = await fs.realpath(record.real);
        if (real.toLowerCase() !== record.real.toLowerCase() || !stat.isFile() ||
            stat.ino !== record.stat.ino || stat.dev !== record.stat.dev ||
            stat.size !== record.stat.size || stat.mtimeMs !== record.stat.mtimeMs) return invalid();
        const buffer = Buffer.alloc(Math.min(4 * 1024 * 1024, stat.size - offset));
        const { bytesRead } = await handle.read(buffer, 0, buffer.length, offset);
        if (bytesRead !== buffer.length) return invalid();
        return { bytes: new Uint8Array(buffer) };
      } finally {
        await handle.close();
      }
    } catch {
      return { status: 422, error: "The selected file changed or became unavailable. Choose it again." };
    }
  });
  ipcMain.handle("sp-calibration-release", (event) => { if (trusted(event)) files.clear(); });
  window.webContents.on("did-start-navigation", (_event, _url, inPlace, mainFrame) => {
    if (mainFrame && !inPlace) files.clear();
  });
}

module.exports = { bindCalibrationPicker };
