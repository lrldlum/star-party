# Starboard calibration picker

| Mode | 1440 px | 390 px |
| --- | --- | --- |
| Starboard cyan | [Desktop](rig-calibration-1440.png) | [Mobile](rig-calibration-390.png) |
| Red night mode | [Desktop](rig-calibration-1440-night.png) | [Mobile](rig-calibration-390-night.png) |

Chromium rendered the desktop shell against an isolated Star Party host. The host served real FITS files from a temporary read-only ASIAIR folder fixture. The browser selected individual flats, saved and reloaded the selection, and cleared it back to Auto. The host rejected paths outside the approved folder with HTTP 422. Both night-mode captures have zero green and blue in every pixel.

The browser run used Linux. Native chooser acceptance on an installed Windows app and testing with a physical ASIAIR remain open.
