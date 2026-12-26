# Star Party web-installer / launcher

A small stub that downloads the current Star Party computer build, checks its
SHA-256, installs it, and launches the app. The stub stays tiny; the full
desktop payload is fetched only when someone installs or updates.

This repository currently packages Windows with **NSIS** (`packaging/windows/desktop/installer.nsi`),
not Inno Setup. The web-installer is a native stub (`StarPartyWebSetup.exe`) that
can run that NSIS payload after the checksum passes. Icon fields on the NSIS
scripts (`Icon`, `UninstallIcon`, `DisplayIcon`) are the equivalent of Inno
Setup `SetupIconFile` / `UninstallDisplayIcon`.

## What the user sees

1. Connecting
2. Downloading Star Party *vX.Y.Z* with a progress bar and MB/s
3. Verifying SHA-256
4. Installing
5. Launching Star Party

Network errors, timeouts, and checksum failures show a clear message. A failed
download is deleted. An existing install is left in place unless the new
payload verified and unpacked.

## Commands

Build the stubs (Linux can cross-compile the Windows `.exe` and assemble the
macOS `.app` tree):

```
bash scripts/build_web_installer.sh
```

Outputs:

- `installer/dist/windows/StarPartyWebSetup.exe`
- `installer/dist/macos/Star Party Setup.app`
- `installer/dist/starparty-websetup` (Linux binary used by tests)

QA against a local or staging server (does not use production):

```
python3 installer/websetup.py --url http://127.0.0.1:8765/downloads/latest.json --channel staging --silent --no-launch --install-dir /tmp/StarParty --platform linux-amd64
StarPartyWebSetup.exe --url http://127.0.0.1:8765/downloads/latest.json --silent
```

Flags:

| Flag | Purpose |
|---|---|
| `--channel` | `stable` reads `/downloads/latest.json`; any other channel reads `/downloads/<channel>/latest.json` |
| `--url` | Exact manifest URL. Disables the production default and GitHub fallback |
| `--silent` | No progress UI. Exit code 0 on success, 2 on failure |
| `--no-launch` | Install only |
| `--install-dir` | Override the install folder |
| `--platform` | Override `windows-amd64` / `macos-arm64` |
| `--timeout` | HTTP timeout in seconds |
| `--retries` | Retry count for temporary network errors |

Environment overrides: `STARPARTY_MANIFEST_URL`, `STARPARTY_DOWNLOAD_BASE`,
`STARPARTY_CHANNEL`, `STARPARTY_GITHUB_MANIFEST`.

Default manifest (when `--url` is not set):

- `https://app.polaroystarparty.com/downloads/latest.json`
- GitHub Releases fallback: `https://github.com/lrldlum/star-party/releases/latest/download/latest.json`

## Manifest

```json
{
  "name": "Star Party",
  "version": "1.0.3.4",
  "channel": "stable",
  "platforms": {
    "windows-amd64": {
      "url": "StarPartySetup.exe",
      "sha256": "<64 hex chars>",
      "size": 12345678,
      "filename": "StarPartySetup.exe",
      "kind": "nsis"
    },
    "macos-arm64": {
      "url": "StarParty-mac-arm64.zip",
      "sha256": "<64 hex chars>",
      "size": 12345678,
      "filename": "StarParty-mac-arm64.zip",
      "kind": "zip"
    }
  }
}
```

`url` may be absolute or relative to the manifest. `kind` may be `zip`,
`app-zip`, `nsis`, `exe`, or `dmg`.

## Icons

Publisher metadata for the stub is **Polaroy Technologies LLC**, copyright
`© 2026 Polaroy Technologies LLC`, website `https://polaroytech.com`, contact
`info@polaroytech.com`.

The web-installer stub uses the frames-and-star installer icons
(`starparty_installer.ico`, `starparty_installer.icns`,
`starparty_installer_icon.png`). Shortcuts for the installed desktop app use
`starparty_app.ico` / `starparty_app.icns`. See
[assets/icons/README.md](../assets/icons/README.md).

## Tests

```
python3 -m pytest installer/tests -q
```

The tests start a mock HTTP server on 127.0.0.1. They never contact production.
