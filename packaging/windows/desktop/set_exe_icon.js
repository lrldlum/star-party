"use strict";

// Embed a multi-size .ico in a Windows .exe. electron-packager's --icon path
// shells out to rcedit.exe, which needs Wine on Linux. resedit writes the
// icon resources in process, so the Linux installer build can stamp StarParty.exe.

const fs = require("fs");
const path = require("path");
const ResEdit = require("resedit");

function usage() {
  console.error("usage: node set_exe_icon.js APP.exe ICON.ico");
  process.exit(2);
}

function main(argv) {
  if (argv.length !== 2) usage();
  const exePath = path.resolve(argv[0]);
  const icoPath = path.resolve(argv[1]);
  const exe = ResEdit.NtExecutable.from(fs.readFileSync(exePath), { ignoreCert: true });
  const res = ResEdit.NtExecutableResource.from(exe);
  const iconFile = ResEdit.Data.IconFile.from(fs.readFileSync(icoPath));
  const groups = ResEdit.Resource.IconGroupEntry.fromEntries(res.entries);
  const targets = groups.length ? groups : [{ id: 1, lang: 1033 }];
  for (const group of targets) {
    ResEdit.Resource.IconGroupEntry.replaceIconsForResource(
      res.entries,
      group.id,
      group.lang,
      iconFile.icons.map((item) => item.data),
    );
  }
  res.outputResource(exe);
  fs.writeFileSync(exePath, Buffer.from(exe.generate()));
}

main(process.argv.slice(2));
