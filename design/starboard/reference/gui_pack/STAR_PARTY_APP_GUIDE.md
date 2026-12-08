# Star Party app: guide to the screens (for GUI updates)

Prepared Dec 8, 2026. This guide describes the Windows desktop app as it is installed on Justin's ASUS TUF laptop today (Windows 1.0.0.8, build 4ec6846) and the new Global / Personal / Coverage views added to the GitHub repo `lrldlum/star-party` (main, PR #71). Each section says which image file goes with it. All images are in this folder.

> **Privacy note:** the latitude / longitude values on the Vote screen (05) were blanked out because they are Justin's home coordinates. No keys, passwords or invite codes appear in any image.

---

## 1. What Star Party is

Star Party (also called StackTogether) is a **live, collaborative astrophotography stacking app**. A group of people each point their own telescope and camera at the same deep-sky object (for example IC 342 or M1 Crab Nebula) during a "star party". Each person's camera controller, usually a **ZWO ASIAIR**, saves raw "subs" (single exposures, FITS files). Star Party copies those subs, calibrates them, checks their quality, and **adds them live into one shared stacked image (the "master")** that gets deeper and cleaner as more subs arrive.

**Who uses it**
- **Host:** runs the Windows desktop app on a laptop (the TUF, with an NVIDIA RTX 2060 for GPU stacking). The host creates the party, invites people, approves join requests, sets the rules, and watches every rig's status.
- **Participants:** join the party from their phones (iPhone app) or a browser, connect to their own ASIAIR, and upload their subs. They see the shared live stack, chat, and vote on the target.
- **ASIAIR:** the small ZWO device on each telescope that controls the camera and stores the frames on its built-in storage (eMMC), a USB drive or an SD card. Star Party only **reads** from it. It never changes or deletes anything on the ASIAIR.

**Platforms and builds**
- **Windows desktop app** (the main product right now): a native window called "Star Party", with no address bar and no console window. Inside, it shows the same **v5 GUI** as the iPhone app, plus a **left sidebar** for desktop navigation.
- **iPhone app and Mac app:** same v5 GUI. By Justin's process rule, no iPhone builds and no Mac work happen until the Windows app is solid and complete. Then all three are converted in one pass and ship the same version together.
- **Public website pages** (Fields, Guide, and the older web "room" page) use a different top navigation bar with the StackTogether logo.

**Look and feel:** dark navy / near-black starfield background, violet accents for buttons and the selected sidebar item, serif headings, and rounded cards. A **Red night mode** (also called "Night vision") turns the whole app red so it doesn't ruin night vision at the telescope. Full color is the default. Red is only turned on with the switch in Profile or the "Night vision" toggle at the bottom of the sidebar.

---

## 2. Navigation map (Windows desktop app)

**Left sidebar, top to bottom** (confirmed from the installed 1.0.0.8 code and screenshots):

| Sidebar item | Opens | Image |
|---|---|---|
| (brand) Star Party · Host app | — | — |
| Current party · Open settings | party switcher → Party settings | 08 |
| Tonight | Tonight (your bench for the night) | 02 |
| Sky | Sky Checker (weather / sky forecast) | 03 |
| Bortle | Bortle (light-pollution class) | 04 |
| Vote | Vote on tonight's target | 05 |
| Live (with a "LIVE" badge) | Host dashboard (01) and the live party screen (06) | 01, 06 |
| Telescopes / Array | ASIAIR on this PC + where your frames are | 09, 10 |
| Calibration | Library (Stacks / Masters tabs) | 12 |
| Masters | Masters (group master and each member's master) | none (page renders blank, see section 15) |
| Chat | Star Parties list (party cards, Create party, Join) | 07 |
| Profile | Profile (avatar, red night mode, sky darkness, rigs, My ASIAIR) | 13 |
| (bottom) Night vision toggle, Host card | red night mode switch, signed-in host | 01 |

**Top bar:** "‹ Back" and the page title. The round telescope icon at the top right opens party chat.

**Website-style pages** (Fields, Guide, legacy room) have a top bar instead: StackTogether logo, tabs Star Party · Parties · Fields · Guide · ASIAIR, and on the right "Host" and "Pair a device" (14, 15).

**Note on code versions:** GitHub `main` (with the merged Codex stacking work, #59–#71) has a different sidebar from the installed Windows app. On main, the sidebar has "Quality", "Archive" and "Gallery" items marked "Soon", has **no Profile item**, and points Tonight / Sky / Bortle / Vote at the host pages (`/host/...`). The installed TUF app (PR #52 branch, not merged) has Profile and no "Soon" items. When planning GUI changes, treat the **installed Windows 1.0.0.8 sidebar (the screenshots)** as what Justin sees.

---

## 3. Live: Host dashboard — `01_live_dashboard.png`

**Purpose:** the host's at-a-glance control panel for the running party: who is online, how much is stacked, and disk space.

**What's on it**
- Title "Star party · 8 Dec" with the subtitle "— host dashboard · 1 rigs".
- Status chips on the right: "Stacking: cuda · NVIDIA GeForce RTX 2060" (GPU in use), "0/1 online", **Pause preview**, **+ Invite**.
- Four summary cards: **Array online** (0/1, with imaging / uploading / idle counts), **Integration** (0h 00m, accepted exposure), **Accept rate** (accepted vs rejected), **Host storage** (GB free, used / total).
- Left column: an **IDLE** status pill, a **Combined** selector, "Preview · waiting", "Asinh · auto" (preview stretch), and **Integration by filter** ("No accepted frames yet.").
- Right column: **Live array** table: Rig, Status, Filter · Exp, Upload, Frames, Hours. One row per rig, with a color-coded status.
- Bottom legend: Imaging (frame within 2× exposure + 60 s), Uploading (< 10 min), Idle (< 30 min), Offline (older).

**Main actions:** pause/resume the live preview, invite people (opens the "Invite to this party" dialog), and watch each rig.

**Known GUI issues**
- QA's click audit found the dashboard's "Live" self-link and "Pause preview" among the controls that did nothing or errored (same as the previous build).
- When the party has no data yet the screen is mostly empty dark panels. There is no preview image until subs arrive.

---

## 4. Tonight — `02_tonight.png`

**Purpose:** your personal "bench" for the night: your totals, tonight's sky, the framing suggestion, and your recent subs.

**What's on it**
- A wide violet **Star Party** button at the top.
- **Your bench · Host** with three stat cards: Subs (89), Hours (5.93), Fields (1).
- **Tonight's sky:** "Sky forecast unavailable." here (links to Sky Checker when available).
- **Suggested · not a command: Framing lock v1:** target (M1 Crab Nebula) with its sky position (RA / Dec of the object, not a location on Earth) and rotation. "On target within 2'. The ASIAIR stays read-only."
- **Master updates:** "When a shared master is rebuilt, it shows up here and as a notification."
- **Recent subs:** a list of light frames by file name, with "accepted · 400 stars · ecc 0.54".

**Main actions:** open the party, check the sky, see framing suggestion, review recent subs.

**Known GUI issues:** "Sky forecast unavailable." appears often. The framing card says "not a command", which may confuse people about whether it does anything.

---

## 5. Sky (Sky Checker) — `03_sky_checker.png`

**Purpose:** tells you whether tonight is good for imaging and which targets are best.

**What's on it**
- "‹ Tonight" back link, kicker "SKY", title **Sky Checker**, a "Red night" link on the right.
- Location chip "B3 · Your saved location" and a sources line (Clouds: Open-Meteo, Seeing & transparency: 7Timer!, Moon: computed, fetched time).
- Day tabs: Tonight / Tue / Wed / Thu, each with a rating (Poor / Fair).
- **Best tonight:** the best target (or "none"), the rating, and the reason ("Held back by seeing, wind gusts 34 mph", "1% · new" moon).
- **Hour by hour:** rows like "10 PM · 9% cloud · see 2 · seeing, wind gusts 34 mph".
- **Next nights:** a card per night with its rating.

**Known GUI issues:** it depends on outside weather services. When location isn't set, it shows "Set your location to see the sky forecast".

---

## 6. Bortle — `04_bortle.png`

**Purpose:** shows how dark the sky is at your saved location (light pollution).

**What's on it**
- Kicker "LIGHT POLLUTION", title **Bortle**, "Your saved location".
- Two big cards: **Bortle class** (3, "Rural sky") and **Sky quality (SQM)** (21.75 mag/arcsec² at zenith).
- Source card: atlas zone, light pollution index, the data source (World Atlas of Artificial Night Sky Brightness 2025) and when it was fetched.

**Known GUI issues:** lots of empty space below the cards on desktop. If no location is saved, it says "Set your location to see your Bortle class · Set location on Profile".

---

## 7. Vote — `05_vote.png`

**Purpose:** the group votes on which target to image tonight.

**What's on it**
- Date kicker, title **Star Party**, "Winner. Closed 12/8/2026, 5:49:18 AM. Most votes win. A tie uses the guide score, then the host's pick. A vetoed target cannot win."
- **Suggested · not a command: Framing lock v1** card for the leading target.
- Progress bar and "1 voted of 1".
- **Your latitude / longitude** with two input boxes and **Save location**. These are used to work out how high each target gets. *(Values blanked in the image.)*
- Candidate cards (e.g. **M42 · Orion Nebula**): altitude, hours above 30°, and score bars for Altitude, Moon, Sky, Filters, total score, vote count, and a big **Vote** button. More candidates (M45 · Pleiades) follow below.

**Main actions:** save your location, vote for a target. The host can veto or close voting.

**Known GUI issues:** the rules text is repeated twice near the top. The location inputs sit in the middle of the voting flow.

---

## 8. Live party screen (inside a party) — `06_live_party.png`

**Purpose:** the live view of one party: the shared stack's progress and the live array of rigs.

**What's on it**
- Top bar: "‹ Back", and a "···" menu at the right.
- Kicker "STAR PARTY · 8 DEC · LIVE PARTY", title (party name, or target like "M1 · Crab Nebula"), "Waiting for the first sub."
- Three tabs: **Dashboard** (selected), **Frames**, **Timeline**.
- Dashboard tab: cards **Array online**, **Integration** (accepted exposure), **Accept rate** (in / rejected), **My hours** (accepted). Then **Integration by filter** and **Live array**.
- **Frames** tab: the live stacked image area with an "Upload from ASIAIR" button, and below it **Live chat** (member count, message list, "Message the party…" box with a send arrow).
- **Timeline** tab: the history of the stack over the night.

**Known GUI issues:** with no subs yet the screen is almost entirely empty. The fresh render has no Windows title bar. The TUF screenshots of the real window show a thin "Star Party" title bar at the very top. In one older capture from 3:30 AM, both **Live** and **Chat** were highlighted in the sidebar. QA's 1.0.0.8 re-test says each page now highlights only its own item.

---

## 9. Chat → Star Parties list — `07_star_parties_chat.png`

**Purpose:** lists your parties and lets you create or join one. The sidebar item is called "Chat", but the page is titled **Star Parties**.

**What's on it**
- "YOUR PARTIES" and a large party card with nebula art: badges LIVE, "0 subs", "YOU'RE IN", name "Star party · 8 Dec", "M1 · Crab Nebula · Host Host · 1 member", member avatars.
- "Party settings" link under the card.
- Bottom: **Masters & Library** row, **Create party** (violet) and **Join** buttons.
- **Create party** opens a "New party" panel: search a target (M45, NGC 7000…), or enter RA / Dec, "Let everyone vote instead", Cancel.
- **Join** opens "Join a party": party number or invite, Open, list of open parties.

**Known GUI issues:** the sidebar label "Chat" doesn't match the page title "Star Parties", which is confusing. A lot of empty space under one card.

---

## 10. Party settings — `08_party_settings.png`

**Purpose:** host-only settings for the current party. Reached from "Current party · Open settings" in the sidebar or "Party settings" on a party card.

**What's on it**
- Kicker "HOST ONLY · FROM THE PARTY SWITCHER", party name, "Code P4 · 1 of 12 rigs · ASIAIR read-only".
- **Visibility:** Public (listed, anyone can ask to join) / Unlisted (hidden, open with the code) / Invite-only (host approves every joiner).
- **Party terms:** Voting policy ("One vote each"), Acquisition policy ("How frames are taken"), Export / data-use policy ("Who may share the stack"), **Save terms**.
- **Waiting to join:** join requests with Approve / Deny. A join request shows the requester's rating, Bortle class and calibration badges, and a rig comparison.

**Known GUI issues:** "Waiting to join" sits at the very bottom, below the fold.

---

## 11. Telescopes / Array → ASIAIR on this PC — `09_telescopes_asiair.png`

**Purpose:** on Windows, the host app connects to the ASIAIR on the local network and chooses where each kind of frame is read from.

**What's on it**
- Kicker "TELESCOPES / ARRAY", title **ASIAIR on this PC**.
- Connection status: "● Connected · 192.168.40.200 · reading Onboard, USB, SD · read-only, nothing on the ASIAIR is changed".
- **ASIAIR address (optional)** input, **Reconnect**, **Disconnect**.
- **Where your frames are:** "Pick the drive and folder for each frame type. Star Party reads only these; it never changes your ASIAIR." Four rows: **Lights**, **Darks**, **Flats**, **Bias & dark flats**, each marked "Default" with the path it uses (e.g. "Autorun/Light or Plan/Light") and a **Change** link.

**Known GUI issues:** none recorded. The ASIAIR's local network address is shown (a private LAN address).

---

## 12. ASIAIR drive and folder picker — `10_asiair_folder_picker.png`

**Purpose:** after pressing **Change** on a frame type, pick the drive and folder that holds those frames.

**What's on it**
- The frame-type rows at the top (Lights shows "Close" while it is being edited).
- **Lights: drive** chips: **Onboard (eMMC)**, **USB drive**, **SD card**.
- **Folder** browser: current path "Onboard (eMMC) / Autorun/Light", "‹ Up one folder", a list of subfolders (e.g. "IC 342 ›"), "0 FITS files in this folder."
- Big button **Use Onboard (eMMC) / Autorun/Light**.

**Main flow:** Change → pick drive → browse folders → Use this folder. The same "Where your frames are" card also appears lower down on **Profile** (below "My ASIAIR"). The iPhone calibration-frames folder picker was fixed in merged PR #25 (Windows 1.0.0.7).

---

## 13. Upload wizard (phone layout) — `11_upload_wizard_phone.png`

**Purpose:** on phones (and in a phone-width browser), uploading from the ASIAIR is an **8-step guided wizard**. On the Windows desktop app the same `/asiair` route shows "ASIAIR on this PC" (09) instead.

**Steps (from the code):** 1 Connect ASIAIR → 2 Location → 3 Select the area → 4 Pick subs → 5 Upload flats? → 6 Upload darks or biases? → 7 Check your choices → 8 Join the party.

**Step 1 shown in the image:** progress dots "STEP 1 OF 8", title **Connect ASIAIR**, explanation ("Subs copy straight off the ASIAIR over its own Wi-Fi. Star Party only reads…"), Wi-Fi name and password fields, **Join ASIAIR Wi-Fi**, ASIAIR address field, **Find my ASIAIR**, and bottom **Back** / **Next** buttons.

**Known GUI issues:** none recorded. Backlog items 14 (ASIAIR with no Wi-Fi) and 15 (other devices) may change this flow later.

---

## 14. Calibration → Library — `12_library_calibration.png`

**Purpose:** your saved sessions: finished stacks and master frames.

**What's on it**
- Kicker "YOUR SESSIONS", title **Library**.
- Two tabs: **☆ Stacks** (selected) and **≋ Masters**.
- Sessions grouped by date ("THU 3 DEC", "TUE 1 DEC"): each row has a thumbnail, target name "IC 342", details ("5h 56m · 89 subs"), and an icon on the right (upload / open).

**Known GUI issues:** the sidebar item "Calibration" opens a page titled "Library". The names don't match.

---

## 15. Masters — (no image included)

**Purpose:** the party masters: the group master and each member's own master, with Compare and Download all.

**What's on it (from a TUF capture and the code):** title "Masters · Masters", "GROUP · 0 subs · 0 min · 0 rigs", "EACH MEMBER'S OWN MASTER", and bottom buttons **Compare** and **Download all**.

**Known GUI issues:** in the TUF capture the whole content area is **blank / black**. Only the title and the two bottom buttons show. The sidebar also highlighted both Live and Masters in that capture.

---

## 16. Profile — `13_profile.png`

**Purpose:** your identity and settings.

**What's on it**
- **Avatar card:** "Host", "Your avatar is your rig. Add a photo of your setup and it shows on party cards and in chat."
- **Red night mode** switch.
- **Sky darkness:** Bortle chip (B3, Bortle 3, "Rural sky · mag 6.6–7.0"), "Estimated from location", **Manual override** 1–9 buttons, **SQM reading** input + Save. "A reading takes precedence over a manual pick and the estimate."
- **Rigs** with **+ New rig**: "Your gear is private. Party members only see your rig photo, name, camera, scope and field of view." A rig holds camera, telescope, mount, reducer/flattener, binning and a photo.
- Further down (below the fold): **My ASIAIR** (paired ASIAIR, Forget this ASIAIR) and the **Where your frames are** drive/folder card.

**Known GUI issues:** the top-right round telescope (chat) button can sit close to the Windows window buttons.

---

## 17. Fields (public website page) — `14_fields.png`

**Purpose:** public list of "fields in progress", the shared masters anyone who agreed at signup can add subs to.

**What's on it**
- Website top bar: "‹ Back", "Star Party home", **StackTogether** logo, tabs Star Party · Parties · Fields · Guide · ASIAIR, right side "Host", "Pair a device".
- Kicker "PUBLIC MASTERS", title **Fields in progress**, "Anyone who agreed at signup can add subs. The preview updates as the master is rebuilt."
- Field card: preview image, "IC 342", "89 subs · 5.93 h · 1 imager", "saved" chip.
- Footer note: "StackTogether stacks calibrated lights only. Darks, bias, and flats stay on your ASIAIR. Masters are shared with everyone who contributed."

**Known GUI issues**
- **Logo overlap:** at the top left, the desktop shell's "‹ Back / Star Party home" buttons overlap the "StackTogether" logo text. This is assigned to Game Development Lead to fix.
- This page has no left sidebar, unlike the rest of the Windows app. It uses the website header.
- Big empty area when there are only one or two fields.

---

## 18. Global / Personal / Coverage views (new, PR #71) — `15_room_global_personal_coverage.png`

**Purpose:** let party members switch the big image between three views of the stacked data:
- **Global:** the combined master from everyone (the current master).
- **Personal:** only your own subs, with a drop-down to choose which of your rig + filter masters to show (e.g. "Rig A · L-eXtreme").
- **Coverage:** a map of how many members' frames cover each part of the image (brighter violet = more members overlap there).

**Where it lives (important):** these three buttons were added to the **older website "room" page** template (`backend/app/templates/room.html`). In the running app, `/party/<id>` is served by the **v5 app** (the same GUI as the Windows and iPhone apps), so **the Windows app and the v5 GUI do not show these buttons yet**. Codex's chunk 13, "Web UI toggles for those views", is the item for putting them in the app's UI. The image is a fresh headless render of the legacy room template from GitHub main, using synthetic party data (members "Host", "Member A", "Member B") and Justin's IC 342 image as the preview. The Coverage picture is a simple synthetic overlap map.

**What's on the room page**
- Website top bar (StackTogether logo, tabs).
- Kicker "TUESDAY 08 DECEMBER · LIVE · 3 PEOPLE IN ROOM", title "Star party · 8 Dec".
- The **Global | Personal | Coverage** button group, plus the personal rig/filter drop-down when Personal is selected.
- The image, a line "IC 342 · 5.93 h · 89 subs · v7", and **End party** (host).
- Right column: **In this room (3)** member list, **Leaderboard** (ranked by minutes in the master).
- **Chat** below the image.

**GUI observations**
- On desktop the image is small and left-aligned, with empty space around it.
- At phone width, the website top bar wraps onto two lines, and the kicker wraps so "ROOM" drops to its own line.
- The buttons are only shown to party members.

---

## 19. Summary of known GUI issues

| # | Issue | Where | Image |
|---|---|---|---|
| 1 | "‹ Back / Star Party home" overlaps the StackTogether logo | Fields | 14 |
| 2 | Sidebar label "Chat" opens a page titled "Star Parties" | Star Parties | 07 |
| 3 | Sidebar label "Calibration" opens a page titled "Library" | Library | 12 |
| 4 | Masters page content is blank/black | Masters | none |
| 5 | Sidebar differs between GitHub main (Quality/Archive/Gallery "Soon", no Profile) and installed Windows 1.0.0.8 (Profile) | Sidebar | all desktop shots |
| 6 | Global / Personal / Coverage buttons are only on the legacy room page, not in the v5 / Windows GUI | Room | 15 |
| 7 | Dashboard "Live" self-link and "Pause preview" flagged in QA click audit | Dashboard | 01 |
| 8 | Large empty areas on screens with little data (Live party, Bortle, Star Parties, Fields) | several | 04, 06, 07, 14 |
| 9 | Website top bar and kicker wrap awkwardly at phone width | Room (phone) | — |

---

## 20. Image list

| File | Screen | Source |
|---|---|---|
| 01_live_dashboard.png | Live: host dashboard | Existing TUF Windows app capture (Dec 8, final 1.0.0.8) |
| 02_tonight.png | Tonight | Existing TUF Windows app capture (Dec 8) |
| 03_sky_checker.png | Sky Checker | Existing TUF Windows app capture (Dec 8) |
| 04_bortle.png | Bortle | Existing TUF Windows app capture (Dec 8) |
| 05_vote.png | Vote (coordinates blanked) | Existing TUF Windows app capture (Dec 8), edited to blank lat/lon |
| 06_live_party.png | Live party screen, Dashboard tab | Fresh headless render of the installed 1.0.0.8 code, empty test party |
| 07_star_parties_chat.png | Chat → Star Parties | Existing TUF Windows app capture (Dec 8, final 1.0.0.8) |
| 08_party_settings.png | Party settings | Existing TUF Windows app capture (Dec 8) |
| 09_telescopes_asiair.png | Telescopes / Array → ASIAIR on this PC | Existing TUF Windows app capture (Dec 8) |
| 10_asiair_folder_picker.png | ASIAIR drive and folder picker | Existing TUF Windows app capture (Dec 8) |
| 11_upload_wizard_phone.png | Upload wizard step 1 (phone width) | Fresh headless render of the installed 1.0.0.8 code at 390 px wide |
| 12_library_calibration.png | Calibration → Library | Existing TUF Windows app capture (Dec 8) |
| 13_profile.png | Profile | Existing TUF Windows app capture (Dec 8) |
| 14_fields.png | Fields (website page, logo overlap) | Existing TUF Windows app capture (Dec 8, final 1.0.0.8) |
| 15_room_global_personal_coverage.png | Legacy room page: Global, Personal, Coverage (desktop width) | Fresh headless render of GitHub main (PR #71), synthetic data |
