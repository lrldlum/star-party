# Getting started

Star Party is for the person who is outside with a camera, not for a cluster admin. The phone app is the main way in. The website is where you look at the shared master and where you pair a spare computer. A desktop bridge is optional.

You are uploading light frames. The simplest path is **calibrated lights**: darks, bias, and flats already applied, in the ASIAIR's own stacker or later. The party stack engine can also take bias, darks and flats per member and rig and calibrate on the server (see [Stacking engine](STACKING_ENGINE.md)); the older plate-solved field pipeline expects calibrated lights.

## 1. Create an account

Open the website and choose **Create account**. The display name is what other people see on a field ("Alex at the pier", not your email).

Tick the consent box. Masters built from your subs are shared with the other contributors and shown on the public field page. If you do not want that, this is the wrong tool.

![Create account](images/signup.png)

## 2. Install the phone app

The app is an Expo project in `mobile/`. You can run it in Expo Go for everything except the raw ASIAIR network share:

```bash
cd mobile
npm install
npx expo start
```

Scan the QR code with Expo Go on Android, or the camera app on iOS. Expo Go is a test build. It is not a store listing.

Set the server on the **Capture** tab. On the same Wi-Fi as the machine running Star Party, that is `http://<that-computer>:8741`. The Android emulator uses `http://10.0.2.2:8741`.

![Phone welcome](images/app-welcome.png)

Store builds (a real icon on the home screen, and the ASIAIR share from a development build) are described in [MOBILE.md](MOBILE.md). They need an Apple Developer account for iOS and a Google Play Console account for Android. This project does not publish either store listing for you.

## 3. Pair a computer, if you want one

The phone signs in with email and password. A Raspberry Pi or a laptop uses a code so you do not type the password into a field computer.

On the website, open **Pair a device** and generate a code. It lasts 15 minutes. You have to be logged in; the page then shows an 8-character code and the exact commands to paste.

On the computer, from the `bridge` directory:

```bash
pip install .
stacktogether-bridge pair --server http://127.0.0.1:8741 --code YOURCODE --name pier-pi
```

Windows is the same command inside `py -m pip install .` after you install Python 3.11 or newer. macOS and a Raspberry Pi use the same `pip install .`.

## 4. Connect to the ASIAIR

Put the ASIAIR on your home Wi-Fi first if you can. ZWO's Plus manual calls this **Wi-Fi Bridge mode** (ASIAIR Settings → Network). The older transfer guide calls it Station mode and says the exclamation mark shows the IP. Your phone then keeps its internet connection, which is what you want: the upload can happen while you image.

The phone's **Capture** tab asks for that IP and the share name. On current units the eMMC share is the one observers call **EMMC Images**. The connection is read-only.

![Capture](images/app-capture.png)

Expo Go and a browser cannot open the SMB port. Use **Import light frames** there (`.fit`, `.fits`, `.fts`, `.xisf`, or 16-bit `.tif`/`.tiff`), or a development build, or the bridge:

```bash
stacktogether-bridge watch-asiair --host 192.168.1.40 --port 445
```

If the only network is the ASIAIR's own hotspot (`ASIAIR_xxxxxx`, initial password `12345678` per the Plus manual), a Wi-Fi-only tablet usually has no internet. The phone copies each finished file into its own storage and uploads after you are back on a network that can reach Star Party. The bridge, on a laptop that is also on the hotspot, has the same limit: it can read the share and will retry the upload when the server is reachable.

A plain folder still works, if the share is awkward:

```bash
stacktogether-bridge watch-folder --dir ~/Lights
```

The bridge waits until a file stops growing, uploads with resume, and skips a file it has already sent. It never writes to or deletes anything on the ASIAIR.

## 4b. Connect a Seestar S50 or S30

Turn on **Save Each Frame** in the Seestar app before the session. Then either put the telescope in Station mode and use **Connect Seestar**, plug it in over USB-C and copy or watch `MyWorks`, or watch a folder you already copied. Star Party reads `Light_*.fit` subs from `<target>_sub` and skips `Stacked_*.fit`. Details: [SEESTAR_SETUP.md](SEESTAR_SETUP.md).

## 5. During the night

Each new light is plate-solved. People on different telescopes land in the same field when the pictures overlap on the sky, even if the filenames and the rotation do not match. A trailed or star-poor frame is held out and shown with the reason. The field page updates its stretched preview as the master is rebuilt.

![Live field](images/target.png)

On the phone, open the field to see the same preview, the contributor list, and each sub's star count, FWHM, eccentricity, and sky level. A notification fires when the master moves forward. Delivering that to a locked phone needs the dev build and notification permission. While the app is open, Tonight lists the updates either way.

![Phone field](images/app-field.png)

## 6. Download the master for PixInsight

On the field page, **Download 32-bit FITS**. On the phone, **Share 32-bit FITS** hands the file to the share sheet (Files, PixInsight if it is installed, AirDrop, Drive). The file is float32, with a WCS, the total exposure, and the contributor names in the header.

Open it in PixInsight and do the cosmetic work there: color calibration, stretch, noise reduction. Star Party has already done the combine.

## 7. When something is wrong

| What you see | What to try |
| --- | --- |
| Subs stay on "queued" | The worker container is not running. `docker compose ps` should show `worker` up. |
| "plate solve failed" | The demo index only knows the synthetic field. For real sky, add astrometry.net index files to the index directory and restart the worker. A FITS that already has a WCS is used as-is. |
| The phone cannot see the ASIAIR | Same Wi-Fi, or the hotspot. Confirm the IP. Guest SMB, no password. Windows sometimes needs SMB signing relaxed; that is a Windows client setting, not something ZWO documents as a menu. |
| Upload sits in "buffered" | The phone is on the ASIAIR hotspot and cannot see the server. Rejoin home Wi-Fi and tap retry. |
| The master looks soft | Trailed frames are rejected. A merely soft frame is down-weighted, not deleted. The note is on that row. |
| Two people did not merge | Their footprints did not overlap by about 30%. A different object, or a solve that landed in the wrong place, opens a second field. |

More on disks, formats, and the share itself is in [ASIAIR storage](ASIAIR_STORAGE_SETUP.md).
