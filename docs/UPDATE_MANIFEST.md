# Desktop update manifest

Star Party desktop apps (Windows and macOS) from Polaroy Technologies LLC read a
signed, SHA-256-verified JSON manifest and install a matching package in place.
Publisher: Polaroy Technologies LLC · © 2026 Polaroy Technologies LLC ·
https://polaroytech.com · info@polaroytech.com. The live server publishes the
same document at:

- `https://app.polaroystarparty.com/api/updates/latest.json`
- `https://app.polaroystarparty.com/latest.json`

Override the lookup URL with `STARPARTY_UPDATE_URL`. If the live server has no
manifest, the app falls back to the GitHub Releases asset
`latest.json`.

## Schema

```json
{
  "schema": 1,
  "version": "1.0.4",
  "release_notes": "What changed.",
  "published_at": "2026-12-26T00:00:00Z",
  "channel": "stable",
  "platforms": {
    "windows-x64": {
      "url": "https://app.polaroystarparty.com/releases/StarPartySetup.exe",
      "sha256": "<64 hex chars>",
      "size_bytes": 12345678,
      "installer": "nsis",
      "silent": true
    },
    "macos-arm64": {
      "url": "https://app.polaroystarparty.com/releases/StarParty-mac-arm64.zip",
      "sha256": "<64 hex chars>",
      "size_bytes": 12345678,
      "installer": "zip",
      "archive": "zip",
      "app_name": "Star Party.app"
    }
  },
  "manifest_sha256": "<sha256 of the canonical body>",
  "signature": "<optional>",
  "signature_alg": "ed25519"
}
```

`windows-x64.installer` may be `nsis` (this repo's installer, silent `/S`) or
`inno` (`/SILENT /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS`). An optional
`delta` object can point at a patch package with its own `url`, `sha256`, and
`size_bytes`.

## Hosting

Set `STARPARTY_UPDATE_MANIFEST` to a `latest.json` path, or place the file at
`$DATA_DIR/updates/latest.json`. The API refuses to serve a manifest whose
`manifest_sha256` does not match.

Write a manifest from built artifacts:

```bash
python scripts/write_update_manifest.py --version 1.0.4 \
  --windows packaging/windows/desktop/StarPartySetup.exe \
  --windows-url https://app.polaroystarparty.com/releases/StarPartySetup.exe \
  --mac packaging/mac/desktop/out/StarParty-mac-arm64.zip \
  --mac-url https://app.polaroystarparty.com/releases/StarParty-mac-arm64.zip \
  --out latest.json
```

Private signing keys stay off the repo. Clients require a valid Ed25519
signature by default, using the baked `packaging/desktop-update/update_pubkey.pem`
or `STARPARTY_UPDATE_PUBKEY`. Unsigned manifests are rejected.
`STARPARTY_UPDATE_URL` must be HTTPS, except loopback HTTP in local tests.
Redirects may not downgrade from HTTPS to plain HTTP.

## Desktop behaviour

- Background check on startup, at most once every six hours, and never blocks
  launch when the network is down.
- Settings: **Check for Updates**, **Update now**, and **Auto-download & install
  updates** (default on).
- Packages download to a staging folder and must match `sha256` and
  `size_bytes` before anything is applied.
- A live stacking session never gets a silent restart. The window shows
  `Update vX.Y.Z ready — Restart to apply`.
