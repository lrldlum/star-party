# Standard rig calibration

Edit a saved rig in the web or Windows app. Under **Calibration sources**, choose a filter and save files from the desktop or a connected ASIAIR. A rig with any saved selection uses only its owner’s picks. A light uses the set saved for its filter. When that filter has no set, the No filter set is used and named in the calibration note. A flat’s FILTER card, including L, does not block saving it into the set you picked. Clear all picks to return to Auto.

The engine subtracts a matching dark from the light, falling back to bias. It subtracts a dark flat from the flat, falling back to bias, then divides the corrected flat by its median. The light is divided by this normalized flat. Missing inputs leave the corresponding operation out. A dark or dark flat is the same exposure when the headers differ by at most 1 ms or 1% of the longer value, whichever is larger, so 0.1917 s and 0.191666 s still subtract. A clearly different exposure is warned, skipped, and not scaled. Other incompatible frames produce warnings. Nonpositive flat pixels use a divisor of one.

## Check one FITS light

Run from the repository root with the backend dependencies installed. Omit any unavailable calibration arguments.

```sh
python backend/tools/calibrate_one.py --light light.fit --dark dark.fit \
  --bias bias.fit --flat flat.fit --darkflat darkflat.fit --out-dir /tmp/comparison
```

[Before and after](before_after.png) shows the original on the left and the result on the right with a shared percentile and asinh stretch. The [LATTE observations from NTHUAC](https://github.com/pcchou/latte-data-processing) are CC0. The example uses one 300-second IC 2177 H-alpha light, a 300-second dark, a 40-second H-alpha panel flat and a bias in place of a dark flat. The headers omit gain and offset. No raw FITS or header data is included.

The [wide cyan](picker-1440-cyan.png), [wide red](picker-1440-night.png), [narrow cyan](picker-390-cyan.png) and [narrow red](picker-390-night.png) views were rendered from the web export in headless Chromium with a fixture rig, saved selection and simulated Windows picker bridge.
