# Phone app builds

The app in `mobile/` is the primary Star Party client. It is Expo SDK 58, so one project covers iOS and Android. Plate solving and stacking stay on the server.

## Mobile Host (2-Person)

A phone can start a lightweight **Mobile Host (2-Person)** party (`host_mode: mobile_2p`, `max_members: 2`) without a Windows PC. The Star Party backend coordinates create, invite/join, ASIAIR or camera-roll/file upload, and a preview-resolution live stack. A third join is refused. PC or GPU hosting remains the path for larger parties and full-resolution raw stacking. Keep the phone awake (`expo-keep-awake`), plugged in if you can, and pause if it gets hot.

## Run it tonight (no store account)

```bash
cd mobile
npm install
npx expo start
```

- **Web:** press `w`. Useful on the same machine as the server. Set the server to `http://127.0.0.1:8741`.
- **Android, Expo Go:** install Expo Go, scan the QR code. Expo Go can sign in, read the guides, browse fields, import light frames (`.fit`, `.fits`, `.fts`, `.xisf`, or 16-bit `.tif`/`.tiff`), buffer them, upload, and share a downloaded master.
- **iOS, Expo Go:** the camera app opens the project in Expo Go. Same limit as Android.

Expo Go **cannot open the ASIAIR SMB port**. Import light frames, or use the desktop bridge, until you make a development build. Everything in [Direct ASIAIR connection](#direct-asiair-connection-dev-build) needs the development build.

On a physical phone, the server URL must be the computer's LAN address, not `localhost`. Android emulators use `http://10.0.2.2:8741`.

## Development build (SMB-capable install)

A development build is a small native app you install yourself. It is still not a store release, and nothing here submits to a store.

What the dev build adds over Expo Go (all already in `package.json` and `app.json`):

| Piece | Why |
| --- | --- |
| `react-native-tcp-socket` | The raw TCP socket the in-app SMB client runs over (port 445). On Android it binds to Wi-Fi, so SMB uses the ASIAIR hotspot while cellular carries uploads. |
| `react-native-zeroconf` | Bonjour browse for `_smb._tcp`. |
| `react-native-wifi-reborn` (+ config plugin) | One-tap join of the `ASIAIR_` Wi-Fi (iOS `NEHotspotConfiguration`, Android `WifiNetworkSpecifier`). Adds the iOS `HotspotConfiguration` and `wifi-info` entitlements and Android fine location. |
| `@react-native-community/netinfo` | Wi-Fi name and phone IP, and "internet is back" to restart uploads. |
| `expo-dev-client` | The dev build itself. |
| `ios.infoPlist` | `NSLocalNetworkUsageDescription`, `NSBonjourServices: ["_smb._tcp"]`, `NSLocationWhenInUseUsageDescription` (iOS only shows the SSID to apps with location access). |
| `android.permissions` | `ACCESS_WIFI_STATE`, `CHANGE_WIFI_STATE`, `CHANGE_NETWORK_STATE`, `CHANGE_WIFI_MULTICAST_STATE` (Bonjour), `ACCESS_FINE_LOCATION` (via the plugin). |

`eas.json` is checked in with `development`, `development-simulator`, `preview` and `production` profiles.

```bash
npm install -g eas-cli
cd mobile
npm install
eas login                 # free Expo account
eas init                  # writes extra.eas.projectId into app.json
eas build --profile development --platform ios
eas build --profile development --platform android
```

Then on the phone: open the build link EAS prints, install, and start the dev server with `npx expo start --dev-client` on a computer on the same network (or build `--profile preview` for a standalone app that needs no computer).

**Before the first build.** `app.json` points at `./assets/icon.png`, `./assets/favicon.png` and three `android-icon-*.png` files. They are not in this repo yet, and prebuild and EAS fail without them. Add the real Star Party icon (it should pass the design check first) or remove those keys.

iOS development builds need a paid [Apple Developer Program](https://developer.apple.com/programs/) membership. EAS will ask you to let it manage the certificate and the provisioning profile, and to register the iPhone (its UDID) for internal distribution. The Hotspot Configuration and Access Wi-Fi Information capabilities are enabled on the App ID by EAS from the entitlements. A free Apple account cannot use those two entitlements: if you only have a free account, remove the `react-native-wifi-reborn` plugin entry and join the ASIAIR Wi-Fi from Settings instead. Everything else still works.

Android development builds need a [Google Play Console](https://play.google.com/console) account only if you want Play's internal testing track. A raw APK from `eas build -p android --profile preview` can be sideloaded without Play.

Do not run `eas submit`. This repo is not published to either store.

## Direct ASIAIR connection (dev build)

The phone talks to the ASIAIR itself. No USB stick, no desktop bridge, no puller service.

### How it works for the user

1. Open a live party and tap **Connect ASIAIR** (or **Connect to ASIAIR** on the Capture tab).
2. Join the ASIAIR's Wi-Fi: **Join ASIAIR Wi-Fi** in the app (iPhone joins any `ASIAIR_…` network; type the name on Android), or **Open Wi-Fi settings**. If the phone says "No internet", stay connected.
3. Tap **Find my ASIAIR**. The first time, iOS asks to allow Local Network access: allow it. The screen shows what it tried and ends at **ASIAIR found**, with the storage it found (EMMC, USB) and how many light subs are on it.
4. **See subs** lists every light frame grouped by target and night: count, size, total exposure, newest time, and (after **Read exposure, gain, filter and temperature from headers**) the FITS values.
5. Pick targets and **Copy**, or tap **Live** on the target being shot: every 10 s the app copies each new sub as soon as the ASIAIR finishes writing it.
6. **Transfers** shows the file being copied, live-mode checks, and the upload queue. Subs wait on the phone while the hotspot has no internet and go to the party stack on their own when the phone is back online (or over cellular, where the OS allows it).

The app only reads. It never writes, renames or deletes anything on the ASIAIR.

### Under the hood

All of the logic is plain TypeScript in `mobile/src/asiair/`, tested in Node against a real Samba server. The only native piece is the TCP socket.

| File | Role |
| --- | --- |
| `smb/client.ts` | Read-only SMB2/3 client: NEGOTIATE 2.0.2 to 3.1.1, guest NTLMv2 or anonymous SESSION_SETUP (SPNEGO, no signing), TREE_CONNECT, CREATE (open existing, read access only), QUERY_DIRECTORY, pipelined READ, CLOSE. There is no write, set-info, rename or delete code. |
| `smb/ntlm.ts`, `smb/hash.ts`, `smb/bytes.ts` | NTLMSSP and SPNEGO, MD4/MD5/HMAC-MD5, little-endian helpers. No Node `Buffer` or `crypto`, so it runs on Hermes. |
| `smb/transport.ts` | `Connector`: the TCP seam. `transport-node.ts` (tests), `rn/transport.ts` (phone). |
| `discovery.ts` | Typed address, then `10.0.0.1:445` when the SSID starts with `ASIAIR_`, then Bonjour `_smb._tcp`, then `asiair.local`, then `10.0.0.1` anyway (iOS often hides the SSID), then a /24 sweep of port 445. A host only counts once an SMB guest login works and one of `EMMC Images`, `Udisk Images`, `Images`, `Samba` answers, so a NAS or PC is never mistaken for the ASIAIR. |
| `listing.ts`, `names.ts`, `fits.ts` | Walk `Autorun/Light/<target>/` and `Plan/Light/<target>/` (skips Dark, Flat, Bias, Preview, stacked/master), group by target and night (noon to noon), parse ASIAIR file names, read EXPTIME, GAIN, FILTER, CCD-TEMP, DATE-OBS from the first 2880-byte header block. |
| `sync.ts` | Incremental copy keyed by share/path + size + mtime. Skips a sub that is still being written: it must be a whole number of 2880-byte FITS blocks, look the same twice, and match the size its own header promises. Resumes from the `.part` bytes already on the phone. A dropped hotspot link reconnects once and resumes. |
| `uploadQueue.ts` | Persistent offline-first queue to `POST /api/stacks/{id}/subs` (file + rig). Backoff on offline/5xx/401, joins the stack once on "join this stack first", stops on 409 (you left the party). |
| `live.ts` | Polls the active target folder every N seconds, copies, pumps the queue. |
| `rn/controller.ts` | App state for the three screens (`app/asiair/index.tsx`, `subs.tsx`, `transfer.tsx`). Uses `GET /api/stacks?party_id=` to find, join or start the party's engine stack. |
| `rn/storage.ts`, `rn/network.ts` | `expo-file-system` storage under `Documents/asiair/`, NetInfo, Wi-Fi join, Bonjour. |

### Tests

```bash
cd mobile
npm install
npm run test:asiair:unit     # no network
npm run test:asiair          # unit + end to end (needs sudo, Samba, the backend venv)
npm run typecheck
```

The end-to-end test starts `scripts/asiair_sim.py`: real `smbd` with read-only guest shares laid out like an ASIAIR, on `10.0.0.1:445` (a loopback alias, so the hotspot path is the real one), plus a decoy SMB "NAS" on `127.0.0.22`. It loads the public sample FITS from `backend/tests/data/public`, runs the engine API from `backend/tests/asiair_e2e_server.py`, and checks discovery, listing, header reads, incremental and resumed copies, a dropped link, the size-stable skip, offline queueing across an app restart, live mode, and that the share is byte-for-byte unchanged afterwards. Set `ASIAIR_PY` to the Python that has the backend requirements and `samba`/`smbclient` installed.

## Notifications

The app polls `/api/me/notifications` and schedules a local notification when a master is rebuilt. That works while the app is installed as a dev or preview build and the user has allowed notifications.

Remote push (the phone is locked, the app is not running) sends the Expo push token to `/api/push-tokens`. The server posts to Expo's push service. For that token to exist you need an EAS project id in `app.json`:

```json
"extra": { "eas": { "projectId": "your-eas-project-id" } }
```

`eas init` fills that in. Without it, Tonight still lists master updates.

## iOS and Android limits worth knowing

- **Local network.** iOS shows a permission prompt the first time the app touches the ASIAIR. The reason string is set in `app.json` (`NSLocalNetworkUsageDescription`).
- **Cleartext HTTP.** A home server on `http://` is allowed (`usesCleartextTraffic` on Android, arbitrary loads on iOS) so you are not forced onto TLS for a pier laptop. Use HTTPS once the server is on the public internet.
- **SMB.** Guest read of port 445 needs a dev build. Expo Go and mobile Safari cannot do it. The fallback is Import light frames (`.fit`, `.fits`, `.fts`, `.xisf`, or 16-bit `.tif`/`.tiff`), which copies the file onto the phone and uploads with retry, including after you leave the ASIAIR hotspot.
- **No internet on the hotspot.** iOS may keep using cellular for internet while on a Wi-Fi with no internet; Android binds the SMB socket to Wi-Fi explicitly. Either way, copied subs are queued on the phone and uploaded when a route to the server exists.
- **Live mode in the background.** iOS suspends the app soon after it leaves the screen, so live mode runs while Star Party is open. Keep the phone awake on the pier, or let it catch up when you reopen it (copies are incremental).
- **Background.** iOS will suspend a foreground upload if you lock the phone for a long time. Leave the app open while a burst of subs is going out, or use the desktop bridge for an unattended pier.


## Master tabs (Nov 14 2026)

`app/master.tsx` (opened from the party room, "Master tabs") shows one tab per
master: Color, L, R, G, B, Ha, OIII, SII, then Blend. Each tab shows that
filter's master preview, sub count, integration time and rigs; a tab with no
subs shows "No subs yet for the <filter> filter". Blend picks Ha → Red or
Ha → Lum, a 0–100 % strength (5 % steps, plus 0/25/50/75/100 shortcuts) and a
blend mode, and shows a before/after split. The blend is rendered by the
engine (`POST /api/stacks/{id}/blend`); the phone never edits the masters.
Tab logic lives in `src/masters.ts` (`npm run test:masters`).
