# Star Party for macOS

This is the native Mac window app. It is the same v5 GUI, Live View and screens as the Windows desktop app and the iPhone app. It is not a browser tab. It does not open Terminal, and it does not ask you to paste a host key.

Double-click **Star Party.app**. The app starts its built-in host, signs in on a private loopback listener with a per-install secret, and opens the live dashboard. Closing the window leaves Star Party in the Dock. **Command-Q** stops the host.

The Mac app checks for updates on startup and from **Star Party > Check for Updates…**. Settings has the same Check for Updates control and an Auto-download & install updates toggle (default on). The zip is SHA-256 checked, staged, and swapped in place with a `.sp-previous` backup. A live stacking session is never interrupted: the banner says Restart to apply.

## Where data lives

```
~/Library/Application Support/StarParty
~/Library/Logs/StarParty
```

ASIAIR USB drives and SMB shares that macOS has already mounted show up under `/Volumes`. Star Party lists those folders. It does not mount a share itself, and it never writes to the ASIAIR.

## GPU

On Apple Silicon, stacking uses MLX Metal when that device answers a tiny kernel. If MLX is missing, PyTorch MPS is tried next. If neither GPU path can run a step, that step runs on the CPU. Intel Macs stack on the CPU. CUDA is not used and is not required. Host status reports `metal`, `mps` or `cpu`.

## Build on a Mac

You need Xcode command-line tools, Node 22, and network access for the pinned Python runtime.

Apple Silicon:

```
bash packaging/mac/desktop/build_app.sh --arch arm64
```

Intel:

```
bash packaging/mac/desktop/build_app.sh --arch x64
```

Both, as separate artifacts:

```
bash packaging/mac/desktop/build_app.sh --universal
```

Outputs:

- `packaging/mac/desktop/dist/arm64/Star Party-darwin-arm64/Star Party.app`
- `packaging/mac/desktop/out/StarParty-mac-arm64.dmg`
- `packaging/mac/desktop/dist/x64/Star Party-darwin-x64/Star Party.app`
- `packaging/mac/desktop/out/StarParty-mac-x64.dmg`

The unsigned alpha is ad-hoc signed. If Gatekeeper blocks the first open, use System Settings > Privacy & Security > Open Anyway, or:

```
xattr -dr com.apple.quarantine "Star Party.app"
```

Allow Local Network when macOS asks, so the app can find the ASIAIR.

An Intel build on an Apple Silicon Mac needs Rosetta, because the bundled x64 Python has to run `pip`. The arm64 build is the one to QA on the M1 MacBook Air.

## Tests (any OS)

```
python -m pytest -q packaging/mac/desktop/tests host/platform/tests/test_macos_volumes.py backend/tests/test_mps_backend.py backend/tests/test_mps_status.py
node --test packaging/mac/desktop/tests/*.test.js
```
