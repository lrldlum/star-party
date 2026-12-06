# Star Party Phase 1 · Live dashboard (design only)

Mockups: `live_dashboard_windows.png` (1280×800), `live_dashboard_windows@2x.png`, `live_dashboard_iphone.png` (390 pt wide, 3×, full scroll length), `00_overview.png`.
Optional night variants (red-only, same layout): `*_red.png`. Source: `html/` (`python3 build.py [--red]`, `python3 shot.py [_red]`, `python3 overview.py`). One fictional data set drives both screens, so every number agrees: party Orion, target M42, 10 rigs (Justin = host; Maya = the phone viewer), 8/10 online.
No app code, no repo edits, no GPU, no spend. No STARLINKED name, logo or styling (its pp.07–08 were used for information placement only).

## Style (matches approved v5)
Tokens: `--pri #F2A65E`, `--acc #62D6BE`, `--surf2 #132233`, `--line #1E3043`, glass `rgba(13,24,35,.78)`; Inter; starfield behind everything; rounded glass cards; pill chips; red LIVE pill; amber primary button. The phone page imports the real v5 `style.css` untouched. Rig pictures are the approved set: Justin = default layout B own photo (stack 32 / switcher 44); Maya, Sam, Leo = drawn badge C; the rest = uploaded-photo stand-ins from the v5 sample set. Filter colours (L white, R red, G green, B blue, Ha crimson, OIII teal, OSC amber) are data-viz only.

## A · Windows host app (1280×800)
- **Title bar** 32 px, **sidebar** 232 px: Tonight, Vote, **Live (selected, amber, LIVE badge)**, Telescopes / Array, Quality, Calibration, Masters, Archive, Chat, Gallery. Greyed + "SOON" tag: Quality, Archive, Gallery. That is one CSS class (`.ni.off`); swap which items are greyed as the roadmap decides. Night-vision toggle and host identity at the foot.
- **Header** (48): "Orion" + red LIVE pill, subtitle, then `8/10 online` chip, Pause preview (secondary), Invite (amber primary).
- **KPI row** (4 cards): Array online (8/10, one segment per rig coloured by status, counts line) · Integration (20h 40m, stacked per-filter bar) · Accept rate (94.0 %, accepted/rejected bar, 392 accepted · 25 rejected) · **Host storage** (148.2 GB free, used of total, bar). Storage is required here and present.
- **Left column (342):** live stack preview tile (LIVE · v42 pill, Combined, **"Preview · updated 42 s ago"** chip, Asinh · auto) above **Integration by filter** (L R G B Ha OIII OSC, hours bar, h m, accepted frames).
- **Right column: Live array** table, 10 rows × 44 px: Rig (avatar, name, HOST tag, last frame age) · Status chip · Filter + exposure + target · Upload state (+ progress bar when uploading) · Frames accepted / rejected + rate · Hours uploaded (↑) and accepted (✓). Legend footer shows the status age thresholds. More than 10 rigs: the table body scrolls inside the card, header and footer stay.

## B · iPhone joiner view (390×844 logical, rendered 3×, 2737 pt long)
Standard v5 Live View chrome: back, ••• button, kicker, h1, three-segment tab control (**Dashboard** · Frames · Timeline), and the fixed dock (Back · Chat · Add subs) at the bottom. Proposal for GDL/Justin: Dashboard becomes the first tab; Histogram moves under •••. v5 has no sidebar and no bottom tab bar on Live View, so none is added.
Order: preview tile (LIVE · v42, Tap to zoom, **Preview · updated 42 s ago**) → 2×2 KPIs (Array online 8/10, Integration, Accept rate, My hours) → small host-storage line → Integration by filter → **Live array** (per rig: avatar, name, status chip, filter · exposure · target, upload state, frames in/rejected, last frame age) → **Hours by member** (accepted vs uploaded, two-tone bar).

## States
- Rig status chips (distinct shape + colour): **Imaging** teal with live dot · **Uploading** amber with up-arrow · **Idle** grey filled dot · **Offline** dashed outline, hollow dot, row at 55 % opacity. Idle rows 85 %.
- Upload state: **Synced** teal check · **Uploading 81 %** amber + progress bar · **Queued · 9** neutral clock · **Last rejected** red · **Failed** red.
- Preview age: fresh = neutral chip. Proposed (not drawn): older than 2 min turns amber "Preview · paused · last good image 4 min ago", image stays visible (per the blueprint rule that a paused preview keeps the last good image).
- Host offline / no data: cards show "—", array shows the empty-state used elsewhere in v5.
- Red night variant: all colour collapses to red-on-black as in v5.

## Telemetry mapping (PR #24 `GET /host/api/party/telemetry`, joiner `GET /api/parties/{id}/telemetry`)
| Mockup element | Field |
|---|---|
| Title "Orion", M42 | `party.name`, `party.target` |
| LIVE pill | derived: `preview` present and `totals.online ≥ 1` (`party.status` is `open`, not "live") |
| 8/10 online (header chip, KPI, phone) | `totals.online`, `totals.array_size`, `totals.online_label` |
| "5 imaging · 2 uploading · 1 idle" and the per-rig segment bar | derived client-side from `array[].status` |
| Rig name, HOST tag | `array[].name`, `array[].host` (match to `members[]` by `member_id`) |
| Status chip | `array[].status` = imaging / uploading / idle / offline |
| Filter, target | `array[].filter`, `array[].target` |
| Exposure "180 s" | `array[].exposure_s` |
| "38 s ago" | `array[].last_frame_at` (client clock) |
| Upload state | `array[].upload_state`: accepted→Synced, rejected→Last rejected, failed→Failed, processing→Uploading |
| Frames 64 / 3, 96 % acc. | `members[].frames_accepted`, `frames_rejected`, `accept_rate` |
| Hours ↑ / ✓ per member | `members[].hours_uploaded`, `hours_accepted` |
| Accept-rate KPI, 392 / 25 | `totals.accept_rate`, `totals.frames_accepted`, `totals.frames_rejected` (`frames_received` for the denominator) |
| Integration 20h 40m | `totals.integration_s` / `integration_hours` |
| Per-filter bars, hours, "66 fr" | `totals.by_filter[f].integration_s`, `integration_hours`, `frames_accepted` |
| "Preview · updated 42 s ago", v42 | `preview.age_s` (tick locally from `preview.updated_at`), `preview.version` |
| Host storage 148.2 GB free of 512 | `storage.used_bytes`, `storage.free_bytes`; total = used + free (host endpoint only) |
| My hours (phone) | `members[]` row for the caller's `member_id` |

Not from telemetry (existing Live View state or new UI): preview image itself, Combined / Asinh · auto / Tap to zoom, Pause preview and Invite buttons, Chat badge, sidebar items.

## Gaps: what the mockup shows that PR #24 does not provide
1. **Upload percent (81 %) and queue depth ("Queued · 9")**: PR gives only `accepted | rejected | failed | processing`. Either add `upload_progress` / `queued_count` to `array[]`, or drop the % and queue wording (Uploading / Synced only).
2. **Host storage on the phone**: the joiner payload deliberately omits `storage`. The phone line needs a joiner-safe field (e.g. `storage.free_pct`) or should be removed. The Windows host view is fully covered.
3. **Rig identity for avatars**: `array[]` has no photo URL, camera or scope fields. Needed to choose the uploaded photo, layout B default, or badge C. Currently the rig sheet endpoint would have to be joined by `member_id`.
4. **"Imaging" threshold vs exposure length**: status is by frame age (<2 min imaging, <10 uploading). With 300 s subs a rig that is imaging normally will flip to "uploading" about 2 min after each frame, then back. Suggest scaling the threshold by `exposure_s` (for example 2 × exposure + upload slack).
5. **`exposure_s` is the last finished frame's exposure**, not the sub in progress; there is no in-progress countdown. The mockup labels it as a plain exposure, not "current".
6. **Per-member hours by filter** and per-filter member contributions are not provided (only per-member totals and per-filter party totals).
7. **Filter name normalisation**: `by_filter` keys come from the FITS `FILTER` header; the mockup assumes L / R / G / B / Ha / OIII / OSC. Needs an alias map (Lum, Hα, O3 ...), and an "Other" row for unknown names.
8. **LIVE pill** has no direct field (`party.status` is "open").
9. Host actions (Pause preview, Invite) and the paused-preview chip need endpoints; PR #24 is read-only.
10. The PR's own failing test (`test_shipped_live_view_uses_the_phone_layout_in_the_desktop_window`) is unrelated to the design, but the desktop Live View must keep honouring the Windows shell layout.

## Self-review (vs v5 references, 2 passes)
Pass 1 fixed: filter colours missing on the phone, stray host dot, avatars blurry at 36 pt (switched to the 44 badges), table columns overflowing and the wrapped legend, "Hours" header clipping, wrapped KPI text. Pass 2 checked text size (min 11 px on desktop, 11.5 pt on phone), no clipped or overlapping text, spacing, hierarchy, and the 8/10 · 392/25/94.0 % · 20h 40m numbers against the sample data (`build.py --check`). Score **9.0 / 10**. Remaining nit: Maya, Sam and Leo badge-C text is small at 32–36 pt (approved asset).
