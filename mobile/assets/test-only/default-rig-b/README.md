# Default rig picture — layout B (our own stills)

Original generated photoreal stills, v2 blue-steel camera (no fins, no logos or
wordmarks). The camera is drawn ~10% larger in the 44/36/32 pt tiles; that scale
is baked into these files, not a runtime change. See
`/workspace/astro/design/redesign_v5/rig_avatars/default_gear_own/`.

These files are intended for a later App Store shipment of the default rig
picture, but EXPO_PUBLIC_DEFAULT_RIG_PHOTO stays off by default and is set
only on the EAS **preview** profile until Justin OKs enabling it for a public
release. Metro resolves these requires to an empty stub on web and when the
flag is off.

The unlicensed ZWO / Sky-Watcher product shots previously in this folder have
been removed. Their sha256s are a permanent denylist in
`mobile/tools/check-no-test-rig-photos.mjs`.

Slots (pre-masked): profile_112 (labels baked in), rigcard_64_rounded14 (14 pt
rounded square, labels baked in), switcher_44 / header_36 / stack_32 (photo only).

See `PROVENANCE.md` in this folder for the v2 restyle note and the sha256 of each still.
