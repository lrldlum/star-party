# Star Party Phase 2 mockups: short spec
Design only, fictional data (party Orion, M42, Justin host, Maya co-host, Sam, Amy, Dev, Eve, Marco, Jenna, Rowan, Leo). Full colour only; red night not done (all colours use the v5 CSS tokens, so night mode follows the existing `.red` set).
Windows = 1280×800 in the shell sidebar. iPhone = v5, 390 pt at 3×. Source: `html/p2.py` (`python3 p2.py && python3 shot.py && python3 overview.py`).

## Shared components
Glass card + caps header · option card (radio) · segmented 2-way · stepper · toggle · slider · percent bar (teal ≥80%, amber 50–79%, yellow <50%) · role chip (Host, Co-host, Contributor, Spectator) · Bortle chip · `HOST ONLY` tag · hint banner (warn / ok).

## 01 Party settings (host only; Windows opens from the party switcher, no sidebar item active)
Components: visibility option cards, party code + copy/new code, capacity steppers with usage bars, waitlist toggle, join-approval segment (Auto / Host approves), co-host-can-approve toggle, pending-requests list (Approve / Deny), roles matrix, terms box, accept-required toggle.
States: visibility public/unlisted/invite-only; approval auto (pending list hidden) or host-approves; rigs full (waitlist on, Approve disabled); no pending (empty state). Phone adds the member-side preview (terms excerpt, "I accept" checkbox, Request to join).
Data: `party.visibility`, `party.code`, `party.capacity.rigs`, `capacity.spectators`, `rigs_used`, `spectators_used`, `waitlist_enabled`, `approval_mode`, `cohost_can_approve`, `terms.{version,text,updated_at,require_accept,reask_on_change}`, `members[].{role,terms_accepted_version}`, `join_requests[].{user,role_requested,camera,optics,bortle,pledge_hours,created_at,expires_at}`, role→permission map.

## 02 Vote (Vote sidebar page)
Components: candidate table (thumb, name, window text, 4 score parts of 25, total /100, vote bar, Vote / Your vote / veto button), live tally bar, deadline countdown, host veto form (reason required), vetoed row (struck through, reason strip), winner card.
States: open (leader highlighted), voted, vetoed, closed/winner (shown as a preview card; real app swaps the page to it), tie (score breaks it). Rule shown: most votes wins, tie goes to higher score.
Data: `vote.{opens_at,closes_at,eligible_voters,voted_count,pending_voters[]}`, `candidates[].{target,hours_above_30,score_alt,score_moon,score_sky,score_filters,total,votes,vetoed_by,veto_reason}`, `my_vote`, `winner`.

## 03 Framing lock (Tonight screen on Windows, Framing screen on phone)
Components: sky thumbnail with FOV box, grid, N/E marker, member dots; frame values; plate-solve status; lock banner with Unlock / Re-solve (host); member card "Framing locked by host" with offset chip and re-center hint; host list of member offsets.
States: unlocked (host edits), locked, member on target (≤ 2′, teal), near (2–5′, amber), far (> 5′, red), offline, solve failed.
Data: `framing.{locked,locked_by,locked_at,ra,dec,rotation_pa,fov_w,fov_h,scale_arcsec_px,solve_status,solve_at,solve_residual,solve_stars,tolerance_arcmin}`, `members[].{offset_arcmin,offset_n,offset_e,solve_at}`.

## 04 Host stack sliders (Live sidebar page, beside the preview)
Components: preview with `Host look applied` chip, histogram with black/mid/white markers, preset chips (Auto, Nebula, Galaxy, Narrowband, Soft), 7 sliders (black point, midtones/stretch, white point, saturation, background neutralize, noise reduction, sharpen), Reset, Apply to party, `HOST ONLY` tag; participant card with read-only `Stretch set by host` chip.
States: preview-only edit (not applied), applied to party, preset selected, reset. Participants never see sliders.
Data: `stack_look.{black,mid,white,saturation,bg_neutralize,denoise,sharpen,preset,applied_version,set_by}`, stack `version`, preview age.

## 05 Contribution pledge and % complete (Telescopes / Array on Windows)
Components: join stepper (step 2 of 3), hours stepper + slider + quick chips, tonight's window bar (dusk/dawn, target above 30°, your pledge), party-goal segmented bar with "+ your hours", profile card, member rows with % bar.
States: pledge edited later from profile; below 50% (yellow) / 50–79% (amber) / ≥80% (teal); over 100% (cap bar, label "done"); no pledge (bar hidden, "No pledge").
Data: `pledge.{user,hours,tonight_window,created_at}`, `party.goal_hours`, `members[].{pledged_hours,accepted_hours}`, percent = accepted / pledged. Accepted hours come from the existing Phase 1 telemetry (`h_acc`). Pledged hours and goal are new fields.
Note: pledged and accepted hours in the mockup are invented and do not match the Phase 1 rig data.
