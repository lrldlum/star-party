# Build Star Party Host on the M1

GitHub Actions does not build or sign this app. You build it on the Apple silicon Mac
(16 GB, Xcode installed), then notarize it there. Nothing in this guide goes into the repo.

The team is POLAROY TECHNOLOGIES LLC. The app is never sent to the App Store, TestFlight,
or the Mac App Store.

## One-time setup

1. Install Python 3.12 for Apple silicon, from [python.org](https://www.python.org/downloads/macos/)
   or with `brew install python@3.12`. The build refuses any other version.
2. In Xcode, open Settings > Accounts > the Polaroy team > Manage Certificates >
   + > Developer ID Application. This needs the Account Holder role. The certificate
   stays in your login keychain. Check it:

```
security find-identity -v -p codesigning
```

You want a line that starts with `Developer ID Application:`.

3. Store notarization credentials in the keychain once. The profile name the script
   expects is `starparty-notary`. Pick one of these. The password or the `.p8` is
   typed or read on your Mac. Do not commit either, and do not put them in GitHub.

App-specific password (created at appleid.apple.com):

```
xcrun notarytool store-credentials starparty-notary --apple-id "YOUR_APPLE_ID" --team-id YOUR_TEAM_ID
```

Or an App Store Connect API key (Users and Access > Integrations > App Store Connect API,
Developer role; the `.p8` can be downloaded once):

```
xcrun notarytool store-credentials starparty-notary --key /path/to/AuthKey.p8 --key-id YOUR_KEY_ID --issuer YOUR_ISSUER_ID
```

## Build

From a checkout of `host-mac-pkg`:

```
bash packaging/mac/build_local.sh
```

What it does: a fresh `packaging/mac/.venv` on Python 3.12 arm64, the pinned requirements
including `mlx==0.32.5`, PyInstaller, the size trim, and `build_info.json` with
`mac_signing` set to `unsigned`. Then it smoke-tests the `.app`.

About how long: installing the wheels is most of it, often 5 to 15 minutes the first time
on a 16 GB M1. PyInstaller is about 1 to 2 minutes after that. The smoke test is under a minute.

Success looks like:

- a line `mac_signing=unsigned`
- `app_bytes` under 600 MB and `zip_bytes` under 250 MB
- `auto probe: active=metal mlx=0.32.5 mlx_imported=yes metal_available=yes reason=ok`
- `smoke passed active=metal`

The unsigned files are `packaging/mac/out/Star Party Host.app` and
`packaging/mac/out/StarPartyHost-mac-<sha>.zip`. If Metal is missing, the probe says
`metal unavailable, CPU` and the smoke still passes on the CPU. On this M1 it should be Metal.

## Sign and notarize

```
bash packaging/mac/sign_notarize_local.sh "packaging/mac/out/Star Party Host.app"
```

It finds the Developer ID in the login keychain (or uses `STARPARTY_SIGN_IDENTITY` if you
set that to the identity name). It signs inside-out with the hardened runtime and
`packaging/mac/entitlements.plist`, submits with
`xcrun notarytool submit --keychain-profile starparty-notary --wait`, staples, and
runs `stapler validate`, then `spctl` and `codesign --verify`. The copy inside the
app stays `signed` (it was sealed before codesign and is not rewritten). The
parent `build_info.json` next to the app becomes `notarized` only after notarytool
and stapler validate succeed. Then it re-zips.

If the keychain has no Developer ID, the script stops and leaves the unsigned zip usable.
Gatekeeper then needs System Settings > Privacy & Security > Open Anyway.

About how long: signing is a minute or two. Apple's notarization wait is often 2 to 15
minutes, sometimes longer.

Success looks like:

- `mac_signing=notarized`
- `spctl` reports the app as accepted
- `codesign --verify` exits 0

A closed lid still sleeps the MacBook. `caffeinate` only keeps it awake while the party
is open and the lid is up.
