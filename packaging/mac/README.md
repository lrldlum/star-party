# Star Party Host on a Mac

This is the Star Party host for Justin's M1 Mac (16 GB, macOS 14 or later, Apple silicon).
Double-click **Star Party Host.app**. It has no window of its own. It starts the host, opens the
browser on the host page, and writes a log. The stack backend is **auto**: Metal when the Mac
has a Metal device, and the CPU when it does not. The app still runs **one stack at a time**.

The app does not change system settings. It does not add firewall rules, launch agents, or login
items, and it does not ask for an admin password. macOS may still ask you two questions. You answer
them yourself.

## 1. First launch (Gatekeeper)

A zip you downloaded from the internet is quarantined.

- **Signed and notarized build.** If the copy was signed with the Polaroy Developer ID and
  notarized, double-click the app. Gatekeeper lets it open.
- **Unsigned build (the alpha, until the signing secrets are set).** macOS blocks the first open.
  Open **System Settings > Privacy & Security**, scroll to the message that Star Party Host was
  blocked, and click **Open Anyway**.
- On **macOS 15**, Control-click > Open no longer bypasses Gatekeeper. Use Open Anyway, as above.
- Or, in Terminal, clear the quarantine flag:

```
xattr -dr com.apple.quarantine "Star Party Host.app"
```

Then double-click the app.

## 2. Local Network

macOS asks for Local Network access so Star Party can find your ASIAIR. Click Allow; if you clicked Don't Allow, enable it in System Settings > Privacy & Security > Local Network.

The `.app` is asked under its own name. The portable fallback (`start_host.command`) runs inside
Terminal, so the permission is granted to Terminal instead.

## 3. Firewall

macOS may ask whether Star Party Host may accept incoming network connections. Click Allow.

That prompt is the only firewall interaction. The app does not add a rule itself.

## 4. Sleep

While a party is open the app runs `caffeinate` so the Mac does not idle-sleep. Closing the lid
still sleeps a MacBook, unless it is plugged in and attached to a display.

## 5. Where your data is

Everything the app writes goes in:

```
~/Library/Application Support/StarPartyHost
```

Logs: `~/Library/Application Support/StarPartyHost/logs/host.log`.

To put the frames on another disk, set `data_dir` in `config.json` inside that folder. The app
still keeps its own config and secrets in the folder above.

## 6. 16 GB and Metal

This Mac has 16 GB of unified memory. The app stacks **one stack at a time**. Do not raise that
until you have seen one stack finish.

This build includes MLX 0.32.5 (the `mlx-metal` library, about 46 MB). `STACK_BACKEND` defaults
to `auto`. If Metal is missing or the device probe fails, stacking continues on the CPU. The
GitHub build machine has no Metal GPU, so its smoke test checks that fallback.

## 7. The three ways to connect

1. **ASIAIR hotspot.** Join the ASIAIR's Wi-Fi. The ASIAIR is at 10.0.0.1. That network has no
   internet, so leave the quick tunnel off. Guests on the same hotspot can use LAN mode. If the
   Mac also has an Ethernet cable to the venue network, guests on the venue network can use that
   address instead.
2. **ASIAIR in Wi-Fi bridge mode.** The ASIAIR joins the venue Wi-Fi. The Mac stays on the venue
   Wi-Fi. LAN mode works for guests on that network. The quick tunnel is optional.
3. **Venue Wi-Fi.** The host and the guests are on the same venue network. Use LAN mode. If the
   venue blocks devices from seeing each other, turn on the quick tunnel (the Mac needs internet
   for that).

## 8. Stop

Double-click **Stop Star Party Host.command**. It reads the pid file in the data folder and sends
a normal stop signal. It does not force-quit and it does not ask for an admin password.

## 9. If the .app will not start

The zip also has a portable fallback. It uses an arm64 Python 3.12 you install yourself (the
python.org macOS installer). No admin password.

1. Double-click `setup.command`. It makes a `venv` in this folder and downloads the pinned
   `cloudflared`.
2. Double-click `start_host.command` for the host, or `start_uploader.command` on a guest laptop.

## 10. Signed and unsigned builds

Signing uses Justin's existing Apple Developer team, **POLAROY TECHNOLOGIES LLC**. There is no
certificate to buy. CI signs and notarizes only when six repository secrets are set. Until then
CI still builds the unsigned `.app` and the log says signing was skipped.
`build_info.json` (in the zip and in `Contents/Resources`) records that:
`mac_signing` is `unsigned`, or `notarized` after Developer ID signing and notarization.

Notarization uses an **App Store Connect API key**. It does not use an Apple ID and it does not
use an app-specific password.

This app is never submitted to the App Store, TestFlight, or the Mac App Store.

The six secret names are:

- `MACOS_CERT_P12_BASE64`
- `MACOS_CERT_PASSWORD`
- `ASC_KEY_ID`
- `ASC_ISSUER_ID`
- `ASC_KEY_P8_BASE64`
- `APPLE_TEAM_ID`

Set them from a checkout of the repo, on the Mac, with `packaging/mac/set-mac-signing-secrets.sh`.
The script prints the names it stored. It does not print the values.

### How to create the secrets

1. In Xcode, go to Settings > Accounts > the Polaroy team > Manage Certificates > + > Developer ID
   Application. This needs the Account Holder role.
2. In Keychain Access, export the certificate plus its key as a .p12 with a new password.
3. In App Store Connect, go to Users and Access > Integrations > App Store Connect API, generate a
   key with the Developer role, download the .p8 (it can only be downloaded once), and note the
   Key ID and Issuer ID.
4. Run the script:

```
bash packaging/mac/set-mac-signing-secrets.sh
```

If `gh` is missing or not logged in, the script prints `brew install gh` and `gh auth login`.

## Known limits

- PyInstaller on Apple silicon can trip over scipy or astropy hooks. Use the `.command` fallback
  in section 9 if the `.app` opens and then quits.
- Local Network permission is per app. Terminal's permission does not cover the `.app`, and the
  `.app`'s permission does not cover Terminal.
- `caffeinate` does not keep a closed laptop lid awake.
- Notarization usually finishes within a few minutes and sometimes takes longer. The CI job waits.
- The `.app` is large because it carries Python and the CPU stack libraries.
