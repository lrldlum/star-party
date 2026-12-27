# Star Party icons

Upgraded **frames-and-star** artwork for the desktop apps and the
web-installer / launcher. Packaging reads only this folder.

| File | Used for |
|---|---|
| `starparty_installer.ico` | Windows web-installer / launcher `.exe`, setup window, and taskbar |
| `starparty_installer.icns` | macOS `Star Party Setup.app` bundle icon |
| `starparty_installer_icon.png` | Launcher UI header / badge (1024×1024) |
| `starparty_installer.png` | 256×256 launcher badge derived from the installer PNG |
| `starparty_app.ico` | Installed Star Party desktop app, NSIS shortcuts, `DisplayIcon` |
| `starparty_app.icns` | Installed `Star Party.app` |
| `starparty_app_icon.png` | 1024×1024 app master PNG |
| `starparty.ico` / `starparty.icns` / `starparty.png` / `starparty-512.png` | Canonical aliases of the **app** icons for existing desktop packaging paths |

## Drop-in replacement

Copy a newer frames-and-star pack over the same names, then rebuild:

```
bash scripts/sync_icons.sh /path/to/frames-and-star-icons
bash scripts/build_web_installer.sh
```

`scripts/sync_icons.sh` accepts either the delivered names
(`starparty_installer.*`, `starparty_app.*`) or the canonical aliases
(`starparty.ico`, `starparty.icns`, `starparty.png`).

The NSIS fields `Icon`, `UninstallIcon`, and `DisplayIcon` are the equivalent of
Inno Setup `SetupIconFile` / `UninstallDisplayIcon`. The NSIS installer uses the
app icon; the web-installer stub uses the installer icon.
