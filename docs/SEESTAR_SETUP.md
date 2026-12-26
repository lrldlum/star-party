# Seestar S50 and S30

Star Party can pull individual sub-frames from a ZWO Seestar S50 or Seestar S30. It reads lights and never writes, renames, or deletes anything on the telescope.

## What to save

Turn on **Save Each Frame** in the Seestar app (Advanced settings) *before* the session. The telescope then keeps every exposure as `Light_*.fit` under `MyWorks/<target>_sub`. If that switch was off, only the on-device stack exists, and those `Stacked_*.fit` files are skipped: they are already integrated and are not raw subs.

Typical layout on the share or USB drive:

```
MyWorks/
  M 42/
    Stacked_60_M 42_10.0s_IRCUT_20260304-213512.fit
  M 42_sub/
    Light_M 42_10.0s_IRCUT_20260304-213512.fit
```

Star Party reads exposure, gain, filter (`IRCUT` or `LP`), sensor temperature, and the camera name from the FITS header. When the header names `Seestar S50` or `Seestar S30`, the sealed optics are filled in if focal length or pixel size is missing (S50: 50 mm f/5, 250 mm, 2.9 µm; S30: 30 mm f/5, 150 mm, 2.9 µm).

## Station mode (SMB)

1. In the Seestar app, open Wi-Fi settings and turn on **Station Mode**.
2. Join the same network as the Star Party host.
3. In Star Party, choose **ZWO Seestar** during setup and use **Connect Seestar**.
4. The host looks for the `EMMC Images` share (also `Images`, `Seestar`, or `MyWorks`) and reads `MyWorks`.

The connection is read-only.

## USB / station storage

Plug the Seestar into the host with its USB-C cable. The telescope appears as a drive named Seestar. Open `MyWorks` and either copy that folder to the host or watch it in place.

## Saved folder watch

If SMB is awkward, copy `MyWorks` (or the `*_sub` folders) onto the host and watch that folder. Set the host capture folder to the copied `MyWorks` path. Star Party picks up new `Light_*.fit` files as they appear and ignores `Stacked_*.fit`, previews, and calibration folders.

## Onboarding

During **Set up your rig**, pick **ZWO Seestar**, then **Seestar S50** or **Seestar S30** to fill the camera, aperture, focal length, and pixel size used for image-scale weighting. You can still edit the rig later on Profile.
