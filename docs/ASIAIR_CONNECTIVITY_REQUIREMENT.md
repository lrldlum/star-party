# Core Requirement: Direct ASIAIR Connection (added Nov 14, 2026, by Justin)

**Requirement.** Star Party must pull image data (subs, stacks, logs) directly off a ZWO ASIAIR. It must not need a separate data-pull step where the ASIAIR first has to join the same home network.

Two acceptable paths:
1. **Integrate with the ASIAIR's own connection.** The phone joins the ASIAIR's Wi-Fi hotspot (the same way the ASIAIR app does) and Star Party reads from it directly.
2. **Read the ASIAIR's local network share.** The ASIAIR exposes its storage (USB drive, eMMC, or microSD) as an SMB share. Star Party reads it directly over whatever link exists: hotspot, station mode, or Ethernet.

## How the ASIAIR exposes data (to verify on Justin's unit)
- **SMB is the only file access.** The ASIAIR has no web interface or FTP server for files. It serves a read-only guest SMB share on port 445. Share names seen on current and older firmware: `EMMC Images`, `Udisk Images` (USB drive), `Images`, `Samba`. Lights are in `Autorun/Light/<target>/` and `Plan/Light/<target>/`; `Dark`, `Flat`, `Bias`, `Preview` and stacked masters sit alongside and are skipped. Each sub's FITS header carries EXPTIME, GAIN, FILTER, CCD-TEMP and DATE-OBS.
- **Hotspot mode:** the ASIAIR is the gateway, typically at 10.0.0.1. Station mode gets an address from the home router's DHCP.
- **No public ZWO API.** The ASIAIR app's control protocol is proprietary and undocumented, so file access through SMB is the supported, stable route. Path 1 effectively means: be on the ASIAIR's Wi-Fi, then use path 2's SMB read.

## Implications for discovery and mounting
- **iOS can't mount SMB inside an app.** It needs a bundled SMB2/3 client library, such as libsmb2 through a native module or an SMB client package. That rules out Expo Go and requires an EAS dev or custom build, which matches the existing "ASIAIR bridge" item.
- **Discovery order:**
  1. Bonjour/mDNS (`_smb._tcp`, host `asiair.local`).
  2. Probe the gateway 10.0.0.1:445 when the phone is on an "ASIAIR_xxxx" SSID.
  3. Manual IP entry as a fallback.
- **iOS Local Network permission is required:** NSLocalNetworkUsageDescription plus NSBonjourServices `_smb._tcp`. The Hotspot/NEHotspotConfiguration entitlement is optional, for a one-tap join of the ASIAIR Wi-Fi.
- **No internet on the hotspot.** While the phone is on the ASIAIR hotspot it may have no internet, and iOS can fall back to cellular. Design flow:
  1. Pull subs to local app storage over SMB.
  2. Queue them.
  3. Upload to the party stack once internet is back, or concurrently over cellular.

  The upload worker must be resumable and offline-first.
- **Incremental sync:** track already-pulled files by path, size and mtime so repeat pulls only take new subs. A live-session mode polls the active `Autorun/Light/<target>` folder every N seconds and pushes new subs into the live stack.
- **Read-only:** never write, delete or rename on the ASIAIR share.
- **Android:** same SMB approach, with WifiNetworkSpecifier to bind sockets to the hotspot network while cellular carries the uploads.
- **Metadata:** parse FITS headers on the device, or upload the headers first, so the party can see target, exposure, filter and timestamps before the pixels arrive. The existing engine's FITS reader already handles ASIAIR/ZWO headers.

## Implementation status (Nov 14, 2026)

Built in the phone app (`mobile/src/asiair/`, screens in `mobile/app/asiair/`) as path 1 + path 2: the phone joins the `ASIAIR_xxxxxx` hotspot and reads the SMB share itself. No USB drive, no separate puller service. Full details and the EAS build steps are in [MOBILE.md](MOBILE.md#direct-asiair-connection-dev-build).

| Requirement above | Where it is |
| --- | --- |
| Bundled SMB2/3 client (iOS can't mount SMB) | `smb/client.ts`: a read-only SMB 2.0.2 to 3.1.1 client in plain TypeScript over a TCP socket (`react-native-tcp-socket`). This replaced the libsmb2 native-module idea: one code path for iOS and Android, and the same code is tested in Node against real Samba. Guest NTLMv2 first, anonymous second, no signing (guest sessions can't sign). |
| EAS dev build, Local Network permission, Bonjour, hotspot join | `app.json` (`NSLocalNetworkUsageDescription`, `NSBonjourServices: _smb._tcp`, location string for SSID, Android Wi-Fi/multicast permissions), `react-native-wifi-reborn` plugin (NEHotspotConfiguration entitlement), `eas.json`. |
| Discovery order | `discovery.ts`: typed IP, `10.0.0.1:445` on an `ASIAIR_` SSID, Bonjour `_smb._tcp`, `asiair.local`, `10.0.0.1` anyway, /24 sweep of port 445. A host must accept an SMB guest login and answer to an ASIAIR share name; a NAS is rejected. Shares are found by trying the four known names. |
| No internet on the hotspot | `uploadQueue.ts`: persistent queue on the phone, backoff, restarts when NetInfo reports internet. Android binds SMB to Wi-Fi (`interface: "wifi"`). |
| Incremental sync, live session | `sync.ts` (path + size + mtime, resumable `.part`, size-stable rule: whole 2880-byte blocks, unchanged across two looks, matches the header's own size), `live.ts` (polls the active target folder every N seconds). |
| Read-only | No write/set-info/rename/delete exists in the client; CREATE is open-existing with read access and full share mode so the ASIAIR is never blocked while writing. The end-to-end test checks the share is byte-identical afterwards. |
| Metadata before pixels | `fits.ts` + `listing.readHeaders`: one 2880-byte read per sub for EXPTIME, GAIN, FILTER, CCD-TEMP, DATE-OBS, OBJECT. |
| Handoff to the engine | `POST /api/stacks/{id}/subs` (existing). New `GET /api/stacks?party_id=N` so the phone can find, join or start the party's stack. |

Tested end to end against Samba laid out like an ASIAIR on `10.0.0.1:445` (`scripts/asiair_sim.py`) and the real engine API: `cd mobile && npm run test:asiair`.

Still to confirm on Justin's ASIAIR and iPhone: the share names and folder layout on his firmware, that his unit accepts guest or anonymous SMB2/3 (Samba-based units do), hotspot throughput for ~50 MB 2600MC subs, iOS Local Network and hotspot-join behavior on a real device, and whether iOS keeps cellular up for uploads while on the ASIAIR Wi-Fi.

## Relationship to existing work
- The stacking engine (`backend/app/engine/`) and applied stretch (docs/STACKING_ENGINE.md) consume the subs this pulls.
- Joins the step-2 app work: ASIAIR bridge, EAS dev build, and the leave policy (subs stay by default).

## Open items to verify with Justin's real ASIAIR
- Exact share name, folder layout and guest access on his firmware.
- Hotspot IP and SSID pattern.
- Real-world SMB throughput over the hotspot for 26 MP 2600MC subs, about 50 MB each.
