# Star Party Setup for macOS (Apple Silicon)

`bash installer/macos/build_setup_app.sh` writes `Star Party Setup.app`.
Double-clicking it runs the stdlib web-installer with `--platform macos-arm64`.

From a checkout:

```
bash installer/macos/bootstrap.sh --url http://127.0.0.1:8765/downloads/latest.json --silent --no-launch --install-dir "$HOME/Applications"
```

The bootstrapper downloads the `macos-arm64` payload from `latest.json`,
verifies SHA-256, installs `Star Party.app`, and launches it. Use `--url` and
`--channel` for local or staging servers.
