# Auto blend (Blend → ✦ Auto)

Auto picks a recipe from the per-filter masters a party has, builds a few candidates, and scores
each against look statistics of well-rated reference images of the same target. Rule-based plus a
statistical match; no machine learning and no paid services. Code: `backend/app/engine/auto.py`.

## Recipes (from the masters that exist)
| Masters | Recipe |
|---|---|
| OSC color only | Color |
| OSC through a dual-band filter (L-eXtreme, L-eNhance, ALP-T, NBZ, Duo…) | HOO (Ha = R, OIII = (G+B)/2) |
| Color + Ha | HaRGB (continuum-subtracted Ha into red) |
| L, R, G, B + Ha | HaLRGB (Ha into red and luminance) |
| Ha + OIII | HOO (plus Foraxx dynamic variant) |
| Ha + OIII + SII | SHO (plus Foraxx and HOO variants) |
| RGB/color + other narrowband | each line into its matching channel |

Candidate strengths come from the relative SNR and integration of the narrowband vs the broadband.

## Look statistics and score
Per candidate (stretched 0..1): 18-bin saturation-weighted hue histogram of the brightest 20% (the nebula),
mean / 90th-pct saturation, per-channel histograms, nebula and background medians and contrast.
Distance = hue EMD + saturation + channel-histogram EMD + contrast/background; score = 100·e^(−1.2·d).

## References
* `AstroBinProvider` (official read-only API v1, `GET /api/v1/image/?subjects=<target>`), used when
  `ASTROBIN_API_KEY` and `ASTROBIN_API_SECRET` are set. Needs a free key requested from AstroBin
  (https://welcome.astrobin.com/application-programming-interface). Each image is fetched into memory at
  gallery size, reduced to the numbers above and discarded; only the numbers and the page link are cached
  (`<stack>/cache/astrobin_<target>.json`, 30 days). Images are never stored, redistributed or displayed.
  The API terms ask apps to show: "This product uses the AstroBin API but is not endorsed or certified by AstroBin."
  Image licenses vary (most are "All rights reserved"); confirm with AstroBin that deriving aggregate stats is fine
  for this use when requesting the key.
* `FixtureProvider` (default without a key): `app/engine/data/reference_stats_mock.json`, MOCK numbers from the
  Star Party sample masters rendered in typical palettes (`tools/make_mock_reference_stats.py`). Not AstroBin data.

## Sources (math re-implemented from the published formulas; no script code copied)
* NBRGBCombination (PixInsight, now obsolete script): C = (N − q·B)/(1 − q), q = narrowband/broadband bandwidth;
  channel + s·(C − median C). https://docs.afternightastro.org/processes/color-composition/nbrgb-combination.html ·
  https://astrodoc.ca/combining-colour-narrowband-images/
* Continuum-subtracted HaRGB in PixelMath (Bill Blanshan, Mike Cranfield): https://cosmicphotons.com/scripts/ ·
  worked example https://smilingj.net/article/2024-01-11-new-technique-to-combine-rgb-and-ha-dat ·
  https://pixinsight.com/forum/index.php?threads/adding-ha-to-red-channel-and-luminance-channel.18021/
* HOO from OSC dual-band and SHO: https://miklosoft.se/combining-channels-with-pixelmath/ ·
  https://chaoticnebula.com/pixinsight-channel-integration/
* Foraxx dynamic palette: https://thecoldestnights.com/2020/06/pixinsight-dynamic-narrowband-combinations-with-pixelmath/ ·
  https://theatr.us/software/astro/foraxx
