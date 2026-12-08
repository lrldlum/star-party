# Two-tier live party stacking, Justin's spec (Dec 8, 2026, pasted in chat)

## 1. Two tiers
- Each participant has a continuously updating personal master per filter and equipment configuration.
- Personal masters feed the party's global master.
- Every accepted sub improves both right away. Don't wait for a personal master to finish.
- Each participant's pipeline keeps:
  - raw lights
  - their own darks, flats, bias and dark flats
  - calibrated and registered lights
  - personal masters per filter and configuration
  - weight and coverage maps
  - rejected frames
  - quality stats

## 2. Different scopes and fields of view
- Plate-solve each incoming sequence.
- Put everything on a common party WCS (world coordinate system).
- Compensate for rotation, pixel scale, framing and optical distortion, using reprojection and drizzle.
- Keep multi-resolution layers: wide-field rigs supply the surrounding nebulosity, long focal-length rigs add fine detail where seeing supports it.
- Never force every rig down to the lowest resolution.

## 3. Weighting each user's contribution
- Don't just average the masters.
- Weight on SNR, FWHM in arcseconds, eccentricity, background noise, cloud and transparency, pixel scale, filter, coverage and saturation.
- Use inverse-variance weighting, background normalization and star-quality weighting.
- Integration time is cumulative across rigs.

## 4. Live UI
- Header: target name, total integration, telescope count, accepted subs, active contributors.
- A row for each contributor: integration time, scope and camera (OSC or mono).
- Toggle between the Global, Personal and Coverage views.

## 5. Mono, color and narrowband
- Keep separate party masters for L, R, G, B, Ha, OIII and SII.
- OSC data contributes to the compatible R, G and B masters.
- Render RGB, SHO and LRGB composites from them.
- Separate dual-band OSC data correctly; don't mix it blindly with broadband.
- The live view changes as compatible data arrives.

## 6. No double counting (critical)
- Keep a weighted signal sum S_i(x,y) and a weight map W_i(x,y) for each participant and filter.
- M_party = sum(S_i) / sum(W_i).
- When a participant's master updates, subtract their old contribution and add the new one, or apply only the delta.
- All accumulators share one grid and one normalization scale.
- This also lets one participant's bad data be removed retroactively without rebuilding the party.

## 7. Live engine vs. final engine

| | Live engine | Final engine |
|---|---|---|
| Processing | Incremental | Full reprocess at the end of the party, from all original accepted subs (not just masters) |
| Resolution | Adaptive preview | Full resolution |
| Updates | Every accepted sub | End of session |
| Rejection | Real-time quality filtering | Advanced pixel rejection |
| Registration | Fast WCS and star alignment | Refined registration |
| Integration | Weighted accumulators | Full calibrated sub integration, with drizzle |
| Output | Live preview | 32-bit FITS masters |
| Stretch | Automatic | Customizable |

## 8. Party strategies with equipment matching
- Maximum integration: similar pixel scales, filters and fields of view.
- Multi-resolution: deliberately mix focal lengths.
- Collaborative mosaic: assign different coordinates to each participant.

## 9. Suggested tech
- Camera connectivity: ASIAIR, ASCOM, INDI.
- FITS: Astropy and CFITSIO.
- Plate solving: ASTAP or Astrometry.net.
- Reprojection: astropy reproject.
- Drizzle: STScI drizzle.
- GPU: CUDA, with tiled GPU integration.
- Live updates: WebSockets.
- Backend: Python and C++.
- Benchmark the host GPU before setting participant limits.
- Open issue: reliable ASIAIR file access across firmware versions and networks.
