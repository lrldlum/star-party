# Starboard Phase 3 screenshots

Chromium rendered the Windows web shell against an isolated local host. The
captures show the empty Equipment state, the rig editor and the first step of
the upload wizard. No ASIAIR was attached to the capture environment.

| Screen | 1440 px | 390 px | 1440 px red | 390 px red |
| --- | --- | --- | --- | --- |
| Equipment and folder picker | [Equipment](equipment-1440.png) | [Equipment](equipment-390.png) | [Equipment](equipment-1440-night.png) | [Equipment](equipment-390-night.png) |
| Rig editor | [Rig](rig-1440.png) | [Rig](rig-390.png) | [Rig](rig-1440-night.png) | [Rig](rig-390-night.png) |
| Upload setup | [Connect](wizard-connect-1440.png) | [Connect](wizard-connect-390.png) | [Connect](wizard-connect-1440-night.png) | [Connect](wizard-connect-390-night.png) |

The browser run exercised rig creation, editing, duplication, default selection,
photo upload and removal, and rig deletion. It checked horizontal fit with
reduced motion enabled at both widths. Every red-mode screenshot pixel had zero
green and blue. All browser test users, rigs, photos and database files were
removed with the temporary host directory.

Host tests cover read-only folder enumeration, the selected drive and folder,
post-party-start transfers and the binding from a unified live party to its
local stack. Installed Windows and physical ASIAIR acceptance remain open.

The named Phase 3 design files are absent from the checkout. The layout uses the
existing Starboard stylesheet, the checked-in Phase 2 references and section 4
of the migration plan.
