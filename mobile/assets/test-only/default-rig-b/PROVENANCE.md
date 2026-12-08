# Default rig pictures — our own photoreal gear (layout B) — v2 "blue-steel, no fins"

## v2 restyle — 26 November 2026, ~4:15–4:45 PM America/New_York (21:15–21:45 UTC)

**Why:** Justin (4:10 PM ET): "Restyle the camera now with a different color and no fins." QA had flagged the v1 merlot-red cap + finned/grille body as too ZWO-styled.
**Result:** a generic cooled astro camera, slate **blue-steel** anodized smooth cylinder, silver ring band, black diamond-knurled nosepiece with flat AR glass window and CMOS die, black rear cap, unlabeled USB-C and power jack. **No fins, no ribs, no grille, no red, no logos, no text.** Applied to BOTH the standalone camera master and the camera on the Newtonian's focuser. Layout B, scope re-crop (70,220,540,820), all sizes, filenames and chips unchanged.
**Why blue-steel:** it is the lightest option that still sits in the v5 palette. Pure graphite disappears on #132233 and the black carbon scope; silver was blown-out plain and read as a flashlight. Blue-steel separates cleanly from both the navy surface and the black/white scope tile, sits with the teal/amber accents, and is clearly not ZWO's red/black.
**Only small tile tweak:** at 44/36/32 pt the left (camera) box got ~10% more of the tile because the new body is stubbier; 112/64 boxes unchanged.

**Method:** first-party `GenerateImage`, text prompts only for the camera (round 1). Rounds 2–3 and the scope camera-swap used only our own generated files as `reference_image_paths`. No manufacturer photos at any point. Prompts below are the actual call text, condensed only where noted. Cut-outs: u2net matte via onnxruntime on CPU (`src/u2net_cut.py`, same u2net model rembg uses; the rembg pip package is not installed on the box) + GrabCut/halo clean-up. No GPU, no rentals.

| Step | File | SHA-256 |
|---|---|---|
| R1A silver (text only) | `raw/cam2_r1a_silver.jpg` | `0342ead348246e8971509a6d1f446488c9b442cccf9962fb3339df8335f90c36` |
| R1B gunmetal + silver band (text only) | `raw/cam2_r1b_bluesteel.jpg` | `79a4b9779c8a5fb72648f781612d49a695374817c0154a921c4b87ab48381ea5` |
| R2 from R1A (rejected: flat grey, low contrast) | `raw/cam2_r2_from_r1a.jpg` | `ed34b0e567a1c15a11742ea492a497d652c08f07669da6633f59ba8c5175addc` |
| R2 from R1B (chosen) | `raw/cam2_r2_from_r1b.jpg` | `a98d03f282a590efdd77f001ccb677611ebc8addbd544694842a71ba3f6053b4` |
| R3 "make this look better" polish = **camera master** | `raw/cam2_r3_polish.jpg` = `raw/camera_master.jpg` | `d97bc95d587d79fabd649a024718c983959b3a9b2ece5073c9ff36554c438055` |
| Scope + new camera, edit of our own v1 scope (**scope master**) | `raw/scope2_r1_camswap.jpg` = `raw/scope_master.jpg` | `d11dc07fb6b9c6da89476586ae026962026924644f39791b5d7915bd694d6378` |
| Scope polish pass (rejected: camera went darker/less like the standalone) | `raw/scope2_r2_polish.jpg` | `c31c1dcaed52f937d9232251e6bf151428383c8a39926f57d59f500ae8320779` |

**R1A prompt (text only):** AAA-quality photoreal studio product photograph of a generic cooled astronomy CMOS camera, hero shot, three-quarter front view slightly above, seamless dark charcoal studio backdrop, soft key light with crisp rim light, realistic contact shadow and subtle reflection. Smooth plain cylinder of satin brushed silver anodized aluminium, NO cooling fins, NO ribs, NO grooves, NO vents, NO grille, NO red or coloured parts. Slightly larger flush matte black rear cap, one thin recessed seam, matte black knurled T-thread nosepiece with a flat glass window showing a rectangular CMOS die. Two small unlabeled ports (USB-C, round power jack). Generic industrial design, not resembling any real brand. No logos, brand names, text, lettering or engraved markings.

**R1B prompt (text only):** same scene; body deep matte gunmetal graphite-grey anodized aluminium with a subtle cool blue-steel tint, completely smooth, NO fins/ribs/grooves/vents/grille, NO red; one thin brushed-silver ring band near the front as the only accent, matte black rear cap, black knurled T-thread nosepiece with flat glass window and visible CMOS die, two unlabeled ports. No brand resemblance, no text.

**R2 (from R1B) prompt:** keep pose/angle/backdrop and smooth no-fin cylinder; change the body to a lighter, brighter cool blue-steel/titanium-silver satin finish so it separates clearly from the dark backdrop; keep silver ring band, black rear cap, knurled nosepiece, flat glass window and dark CMOS die; make the window clean anti-reflective glass with a faint violet coating reflection; AAA product-render quality, rim light on the top edge, realistic contact shadow. (R2 from R1A asked for deeper titanium grey, a wider smooth gunmetal rear section and a refined window; came back flat grey, so it was dropped.)

**R3 prompt:** "Make this look better." Keep exact design, pose, framing, colours and backdrop; polish only (micro-detail, anodized grain, speculars, edge highlights, window glass, seams, contact shadow). No text, logos, fins, red or extra parts. Round 2 was kept as the passport; the polish did not drift.

**Scope camera-swap prompt (reference = our own `raw/scope_master_v1_red.jpg`):** edit this photo of a 6 inch carbon-fibre Newtonian; keep EVERYTHING identical (tube, white rings, dovetail, finder, focuser knobs, pose, framing, backdrop, lighting); ONLY replace the red camera with a smooth plain cylindrical slate blue-steel anodized camera, NO fins/ribs/rear grille, thin silver ring band near the front, smooth matte black rear cap of the same diameter. No red, no logos, no text. Pixel check against v1 outside the camera box: mean abs luma diff 3.4/255, only 1% of pixels differ by >30, so the scope is unchanged.

**Cut-outs v2:** `raw/camera_master.jpg` → u2net matte → smoothstep tighten, halo removal, hole fill → `cut/clean/camera_own.png`. `raw/scope_master.jpg` → u2net; the v1 clean scope alpha is kept everywhere outside the camera/finder box, GrabCut inside it, and the dark backdrop pocket between camera and finder removed → `cut/clean/scope_own.png`. Red-pixel scan of both cut-outs and the 112@3x tile: 0 pixels.

**Backups of v1 (merlot/finned):** `raw/camera_master_v1_red.jpg`, `raw/scope_master_v1_red.jpg`, and the whole v1 deliverable in `backup_v1_merlot/` (handoff_B, badges, cut, overview PNGs, old PROVENANCE, scripts). `raw/camera_master_pre_glass.jpg` and all `raw/own_*` files are v1 and are no longer used.

### v2 REVIEW (honest)

| Criterion | Score | Notes |
|---|---:|---|
| Generic / no-brand resemblance | 9.5 | No red, no fins, no grille, no ZWO-style cap or cone, no text. Blue body + silver band + black caps is a common industrial look, not any one maker's trade dress. |
| Reads as an astro camera at 44 and 32 pt | 9.0 | Blue cylinder with a dark window and the Newt face beside it reads as camera + scope; at 32 pt it is a compact cylinder, less detailed than the finned v1 but better separated from the background. |
| Photorealism | 9.3 | Clean anodized grain, believable window, soft contact shadow; same studio look as the scope. |
| Cut-out quality | 9.1 | Standalone camera matte is very clean. The scope cut-out has a faint dark soft edge under the focuser camera (outside every tile crop, only visible in the full source cut-out on a light background). |
| Standalone vs focuser-mounted consistency | 9.1 | Same colour, silver band, black cap, no fins. The mounted one is a smaller, differently lit render, and its nosepiece is hidden by the focuser. Same design, not pixel-identical. |
| Zero branding | 10 | Checked at 1:1 and on the 3× crops. |

Remaining weak spots: the camera is plainer than a real cooled camera (no visible cooler detail by design); the mounted camera is not pixel-identical to the hero camera.

---

# v1 (superseded: merlot red, finned) — kept for the record

## (v1 title) Default rig pictures — our own photoreal gear (layout B)

26 November 2026, afternoon, America/New_York.

These stills were made so the App Store build can ship a default rig picture that we own. No manufacturer product photographs were used as image-edit references. No logos, brand names, model text, or engraved wordmarks appear on the gear.

Tool seeds: the GenerateImage tool did not return a numeric seed. Identity is the SHA-256 of each 1024×1024 JPEG, the local path, and the original tool asset filename (hash).

## How the images were made

**Tool:** first-party `cursor.studio` `GenerateImage` (text `description`, optional `reference_image_paths`, `aspect_ratio` 1:1). Output size 1024×1024 JPEG.

**Playbook** (`/workspace/learn/x_posts_2026-11-15.md`): several directed rounds; prompts explicitly asked for AAA quality, studio lighting and shadows; final pass was “make this look better,” with the previous round kept as a passport if the polish drifted. It did not drift.

**References:** text-only in round 1. Rounds 2 and 3 used only our own round-1 / round-2 files as `reference_image_paths`. Copyrighted product photos were never fed in.

**Prompt record:** verbatim tool-call text was not retained after context compaction. The prompts below are reconstructed from the session notes of each round (art direction, constraints, and the directed fixes that were actually applied). They are the working prompts, not a word-for-word dump.

### Round 1 — text only, two variants each — ~2:39 PM ET

**Camera A** → `raw/own_cam_r1a.jpg`  
SHA-256 `b99811352ae4674a90f9bcc17ae71f1d73b778a887f2b9158931ce661f257024`  
Tool asset `b9981135…7024.jpg`.

Reconstructed prompt: AAA-quality photoreal product photograph, studio lighting, soft contact shadows, seamless dark studio background. A cooled astronomical CMOS camera, cylindrical body. Front section in deep merlot / wine-burgundy anodized aluminum — not cherry or orange-red, and not a copy of any manufacturer’s trade dress. Black mid and rear cooler with longitudinal barrel cooling fins (not a copy of a radial or house fin pattern) and a concentric-ring rear ventilation grille. Front: knurled T-thread nosepiece, a flat protective window, a rectangular CMOS sensor visible behind the glass. Side ports: one USB-C and a 12 V barrel jack, unlabeled. No logos, no brand names, no model text, no engraved wordmarks anywhere on the body. Three-quarter front view, slightly above, hero product shot.

Kept: merlot dress, knurled T-ring, longitudinal fins, concentric grille, clean unlabeled ports. Issue: the window read more like a curved lens than a flat window over a sensor.

**Camera B** → `raw/own_cam_r1b.jpg`  
SHA-256 `e6f60c93c8037d47625319ac7c5dd767d6c917342f9c399e0de72f6633f5a571`

Same quality and no-branding constraints. Variant dress: oxblood beveled front cap, flat window with a clearly rectangular sensor, hex-mesh rear grille, two USB-C ports and a knurled power connector, small feet. Kept as an alternate (very clear sensor-behind-glass) but the merlot + concentric grille + knurled T-ring path was chosen as the more complete, less trade-dress-like camera.

**Scope A** → `raw/own_scope_r1a.jpg`  
SHA-256 `c6d82bb7e535fe2bc9c82071038dd44d7d2e4156cfaa37d8c275b253741187b5`

Reconstructed prompt: AAA-quality photoreal product photograph, studio lighting, soft shadows, seamless dark studio background. A short, fat 6-inch f/4 600 mm imaging Newtonian (tube length roughly four times the aperture). Carbon-fiber tube, white front and rear rings, white CNC tube rings, a dark dovetail bar. A dual-speed focuser near the front of the tube, with a cylindrical merlot-and-black cooled camera attached in the focuser train. A small finder. No logos, no brand names, no model text, no engraved wordmarks, no green accent bar. Three-quarter front view.

Kept: short fat carbon tube, white rings, dual-speed focuser near the front, merlot camera, rings + dovetail, mini finder. Issue: the camera was a bit boxy and slightly perched on a plate rather than clearly in the focuser.

**Scope B** → `raw/own_scope_r1b.jpg`  
SHA-256 `3319e9d733da6245061d752ca9fc4ee5cd93eeab648a115ef2c111995e72f6e9`

Ivory-tube variant. **Rejected:** the heatsink / camera anatomy read as an SCT hybrid, not a 6″ f/4 imaging Newtonian.

Every round-1 frame was inspected at 1:1 for hallucinated typography. None found.

### Round 2 — directed pass, our r1 files as the only references — ~2:41 PM ET

**Camera from r1a** → `raw/own_cam_r2_from_r1a.jpg`  
SHA-256 `3ee2052e47b921868ac06da466aed1e47e840ccc728ebd20e48a13e21e12bb31`

Direction: keep the merlot cylindrical body, knurled T-ring, longitudinal fins, concentric grille and unlabeled ports. Replace the lens-like window with a flat protective window and a clearly visible rectangular CMOS die with gold bond-wire pads. AAA quality, studio lighting and shadows. No logos or text.

This became the camera direction (the sensor tell landed).

**Camera from r1b** → `raw/own_cam_r2_from_r1b.jpg`  
SHA-256 `196fbcf1ce15e3c7dcad4965b60f9f5c486f3523ef38daaf51f2a13aac0c3bdc`  
Polish of the oxblood / hex-grille alt. Kept as an alternate, not the master.

**Scope from r1a** → `raw/own_scope_r2_from_r1a.jpg`  
SHA-256 `345d8c21db2a11736bb6c3e09a4871a6b2ed5c535e0d6a46de12c60564ea909e`

Direction: keep the short fat carbon 6″ f/4 tube, white rings, dovetail, dual-speed focuser near the front. Make the camera a cylindrical merlot cooled cam clearly in the focuser train, not a square box on a saddle. AAA quality, studio lighting and shadows. No logos or text.

Improved. A small mid-body saddle remained; the attached camera’s rear fins were radial rather than longitudinal (so the left and right tiles are not pixel-identical cameras). A rectangular recess on the saddle was inspected at 2× and is a blank plate, not lettering.

### Round 3 — “Make this look better” polish — ~2:43 PM ET

**Camera master** → `raw/own_cam_r3_polish.jpg` = `raw/camera_master.jpg`  
SHA-256 `da20a363fe0a9a1b8ea0e0c55f0e9784a2cdc7b60f430748c25d05613a654931`  
Tool asset `da20a363…4931.jpg`.

Prompt (reconstructed): Make this look better. Keep the same camera: merlot cylindrical front, knurled T-thread, flat window with a visible rectangular CMOS die and gold bond pads, black longitudinal fins, concentric rear grille, unlabeled USB-C and barrel jack. AAA-quality photoreal product photograph, studio lighting, soft contact shadows. No logos, no text, no wordmarks. Do not change the design language.

On-model. The die and metal work sharpened. The protective-window reflection is still a little weak (the die almost reads as uncovered). No typography.

**Scope master** → `raw/own_scope_r3_polish.jpg` = `raw/scope_master.jpg`  
SHA-256 `9177da72bdbee70852534267f5d98b81dc2453dc3a29b83f7630ae3e0705f6a7`  
Tool asset `9177da72…f6a7.jpg`.

Prompt (reconstructed): Make this look better. Keep the same 6-inch f/4 600 mm imaging Newtonian: short fat carbon tube, white front and rear rings, white CNC tube rings, dark dovetail, dual-speed focuser near the front with the cylindrical merlot camera in the focuser, small finder. AAA-quality photoreal product photograph, studio lighting, soft shadows. No logos, no text, no wordmarks. Do not turn it into a different class of telescope.

On-model, close to r2. Saddle recess still blank. No typography at 2× zoom.

## Cut-outs and composite

- CPU rembg 2.0.88, `u2net`, `providers=['CPUExecutionProvider']`, `CUDA_VISIBLE_DEVICES=""`. No GPU was rented or used.
- Camera matte: clean on the first pass; a few far wisps of studio shadow were dropped. RGB restored from the master JPEG.
- Scope matte: rembg went semi-transparent on the dark rear carbon (studio background and the tube were close in luminance). GrabCut seeded from the rembg core restored a solid tube alpha; original JPEG RGB was kept. A narrow leftover studio bridge between the camera fins and the finder dew cap was punched with a feathered polygon (coordinates in `src/clean_cutouts.py`). A first, more aggressive punch nicked the dew cap and was discarded; the v4 polygon is the one in the shipped cut-out.
- Layout B (split camera | scope, hairline `--line` divider) on `bg_app_starfield_dim`, same chip rules as the photo test: `OSC` · `ASI2600MC` · `600mm Newt` at 112; `2600MC` · `600 N` on the 64 pt rounded-14 card; photo only at 44 and below. There is no shipped 64 pt circle (chips clip); a photo-only 64 circle exists only for the in-situ profile identity row.
- Handoff sizes match `handoff_B_test`: 112 / 64 / 44 / 36 / 32 at @1x @2x @3x, pre-masked RGBA.

## What we did not do

- Did not use ZWO, Sky-Watcher, or any other manufacturer photograph as an img2img or style reference.
- Did not copy ZWO trade dress: merlot rather than cherry/orange-red; longitudinal barrel fins; concentric rear grille; knurled T-ring.
- Did not modify `default_gear/`, `default_gear_photo/`, the app repo, the server, or the tunnel.
- Did not message anyone. Mockups only.


## Handoff polish — 26 November 2026, ~3:00 PM America/New_York

Justin approved this generated set, via Chief of Staff ("Let's do that"), to replace the ZWO / Sky-Watcher photos in the test build. This pass is the handoff polish for the Game Development Lead.

### 1. Scope tile re-crop (must)

Every layout B asset now uses a front-aperture crop of the same scope cut-out, `SCOPE_CROP = (70, 220, 540, 820)` on the 1024² master, instead of the full 3/4 OTA. The tile shows the open front aperture and white front ring, a length of carbon tube, and a hint of the dual-speed focuser (knobs plus a sliver of the merlot camera). At 44 and 32 pt the dark opening and white ring are the clear read.

Chip placement was re-checked after the crop. At 112 and 64 the scope box is shorter and sits higher (`ota_h = 0.55`, `ota_y = 0.06`) so `OSC` · `ASI2600MC` · `600mm Newt` and `2600MC` · `600 N` stay on the bottom scrim and do not cover the ring. At 44 and below the scope fills more of the half-circle (`ota_y = 0.10`, `ota_h = 0.70`). No chip copy changed.

### 2. Camera window glass (quick, done)

A faint, realistic reflection was painted on our own camera master only (no new generation, no third-party photo). Passport: `raw/camera_master_pre_glass.jpg` (SHA-256 `da20a363…4931`, the r3 polish). The edit is a feathered perspective quad over the protective window, with a cool-white top-left sheen, an elongated diagonal specular, and a thin inner-lip catch. No text was added. New master: `raw/camera_master.jpg`, SHA-256 `0319420515c7d1083acd5b3e83247628e7cf7cd5eb110caf6c4e1e7797f4b89f`. The existing rembg alpha was reused; only RGB changed. Re-inspected at 1:1: the die still reads, now clearly behind glass; no logos or lettering.

### 3. Focuser-mounted camera match (skipped)

Not done. The hero camera is a 3/4 front view with longitudinal fins; the camera on the focuser is a smaller, more side-on body with radial rear fins and different lighting. A new GenerateImage pass on the whole scope would risk drifting the aperture and ring we just cropped for, and could hallucinate typography. A local composite of the hero body onto the focuser would not match perspective or light. It was not a quick, safe edit. The focuser camera still reads as a merlot cooled cam at badge size; the left tile carries the hero likeness.

---

## REVIEW

Inspected at 1:1 on the masters (including the glass before/after), on the 2× gear-only sheet, and at every app size (44 and 32 enlarged 3×, not redrawn). Zero typography or logos on the gear.

| Criterion | Was | Now | Notes |
|---|---:|---:|---|
| Likeness — cooled OSC cam | 9.3 | 9.4 | Same merlot cooled OSC, now with a faint window reflection so the CMOS die reads as behind glass. |
| Likeness — 6″ f/4 Newt | 9.1 | 9.4 | The tile is now the face of a Newtonian: dark aperture, white front ring, carbon, focuser hint. Unmistakable at hero size and at 32 pt. |
| Photorealism | 9.2 | 9.3 | Glass pass is subtle and holds at 1:1. Scope master unchanged. |
| Cut-out quality | 9.1 | 9.1 | Unchanged matte; only the camera RGB was updated. The front-ring crop uses the existing clean edge. |
| Readability at 44 and 32 pt | 9.0 | 9.4 | Dark aperture + white ring is now the clear right-tile read. Merlot cylinder still holds the left. |
| Zero branding | 10 | 10 | Re-checked at 1:1 after the glass edit. No logos, wordmarks, or lettering. |
| **Overall** | **9.2** | **9.4** | Ready for handoff. |

### Remaining likeness gaps

- The focuser-mounted camera still has radial rear fins and is not pixel-identical to the hero camera. Skipped; see §3 above.
- The glass reflection is a painted sheen, not a new render. It is faint and reads correctly.
- The badge crop omits the rear cell, finder, and most of the dovetail, by design, so the Newt face can carry 32 pt.

None of these drop the set under 9/10.

## v2 handoff SHA-256 (15 pre-masked tiles)

These are the 15 drop-in `handoff_B` / `mobile/assets/test-only/default-rig-b/` tiles
for the v2 blue-steel restyle (same filenames as v1). They match `ALLOWED_OWN_SHA256`
in `mobile/tools/check-no-test-rig-photos.mjs`. The v1 merlot/finned hashes are on
the denylist and must not ship.

| File | SHA-256 |
|---|---|
| `rig_default_B_own_header_36.png` | `1d2dab17aa22a7c9b78e32555ae6f60abe16bb2ff905e5898341b58929ab4cf6` |
| `rig_default_B_own_header_36@2x.png` | `89f646dfb1f784c1091001209f0eb68d1c0307e9a9c79f779746e8d5681598f7` |
| `rig_default_B_own_header_36@3x.png` | `c66a5f7009ed53a13255efe549ed5c09ce8c4a75962ea63ea7ab7d9a6e4b1bd4` |
| `rig_default_B_own_profile_112.png` | `a59fc9cce394bb450e6a24dcc598ed82ac424e3c6a7cf37bc2616030f1a4d5e0` |
| `rig_default_B_own_profile_112@2x.png` | `e8ee6dccae6837860925215d4b610f9d8a62ac9404fda106a6896b6cb637bda4` |
| `rig_default_B_own_profile_112@3x.png` | `21553dd33db5eee522348ccdf318d875918a41741865135aa2b2ee3bd5c7f11b` |
| `rig_default_B_own_rigcard_64_rounded14.png` | `f1162287e9b1fd79d2a8a42ab640326689a2f742d74c9ec96eedde7ed8abec34` |
| `rig_default_B_own_rigcard_64_rounded14@2x.png` | `a2dbc4227895be0ec29034dc07ad4b7442e0db96cc2a5022a17f8338e5cfc90d` |
| `rig_default_B_own_rigcard_64_rounded14@3x.png` | `4638e3180e178fcafabf854d26bf5ca27fc7fece1ed675deebf71654f5bb24d6` |
| `rig_default_B_own_stack_32.png` | `f1e496f9493c76281f511814e3427bc7fea90d381cfb35bf9a5ba922a13864df` |
| `rig_default_B_own_stack_32@2x.png` | `3b6b190bb6957f16ce20b491271909573da421da1c1d934644429ebffad6c82c` |
| `rig_default_B_own_stack_32@3x.png` | `3834b8fbec74daa43a9c45e0d3896be39793ee4af55f9fe08f6be5ccea28648d` |
| `rig_default_B_own_switcher_44.png` | `dbc44cb294c8b3dc27a63a9d9f98493dfbc3e57f8fb7e1aa55d6b3c9ce41732d` |
| `rig_default_B_own_switcher_44@2x.png` | `aaa41d9c45cb27f31941a0dc4ade98da57c50e26a391de1b5c880e15118de242` |
| `rig_default_B_own_switcher_44@3x.png` | `e5a84d2c41698333e1f16a7013280539a86ae7bb593c54afaf498d973e03ea1f` |

