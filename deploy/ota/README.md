# OTA ad hoc install (itms-services)

Free HTTPS over-the-air install page for an ad hoc iOS IPA built on Justin's Mac.
The phone opens the page in Safari and taps **Install StackTogether &lt;version&gt;**.

This is a **separate** cloudflared quick tunnel. It must never share a process,
pid, or log with the live API tunnel.

## Commands

```bash
# After the IPA lands (example):
/workspace/astro/repo/deploy/ota/ota-publish.sh \
  /workspace/astro/mac-build/StackTogether-4e49d0f.ipa

# Stop only the OTA http server and OTA tunnel:
/workspace/astro/repo/deploy/ota/ota-stop.sh
```

`ota-publish.sh` prints the page URL (the only line after the log lines).

## Isolation from the live app tunnel

- Live API cloudflared is started as `cloudflared tunnel --url http://127.0.0.1:8741`
  (supervisor, `recover-stale-tunnel.sh`). Those scripts `pgrep`/`pkill -f` that
  exact pattern and read only `/workspace/astro/tunnel.log`. They cannot see or
  kill the OTA tunnel.
- `publish-server-config.sh` and `tunnel-watchdog.sh` take a trycloudflare URL
  only from `$ASTRO/tunnel.log` (never from `ota-site/`), and publishing also
  requires `/api/health` to return `{"ok": true, "service": "stacktogether"}`.
  The OTA site has no such endpoint, so `server.json` cannot pick up this URL.
- Default OTA port is **8780** on 127.0.0.1. This is not 8741 (API), 7844 (edge
  forwarder), 8790 (box egress tunnel), or 8791 (egress proxy).
- Logs and pidfiles live under `/workspace/astro/ota-site/` (`http.pid`,
  `cloudflared.pid`, `cloudflared.log`, `url.txt`).
- The OTA cloudflared still uses `--edge 127.0.0.1:7844` so it can reach
  Cloudflare on this box. The forwarder already accepts multiple connections.

## Limits

- The device UDID must already be in the ad hoc provisioning profile.
- Quick-tunnel URLs expire; re-run `ota-publish.sh` to get a new page URL
  (the IPA file can stay).
- Actual phone installation is not testable from this box.
