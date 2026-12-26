# Star Party: many parties, any target

Since Nov 21 2026 any signed-in user can start a party on any target, several parties can be open at
once, a user can be in several, and the host can change a party's target. Voting is optional.

## API

| Method | Path | What |
| --- | --- | --- |
| GET | `/api/parties?status=open\|closed\|all` | Parties with `target` {name, ra, dec, visibility}, `host`, `member_count`, `is_member`, `stack`. Default `all` (unchanged for old callers). |
| POST | `/api/parties` | `{"target": {"name": "NGC 7000"}}` or `{"target": {"name": "My field", "ra": 312.75, "dec": 30.68}}` goes live at once and opens that party's engine stack. `{"voting": true, "target"?: ...}` opens a vote with the pick plus the usual suggestions (M42, M45, M31, M1). The creator is host and member. Closing the vote also opens the stack. `{"host_mode": "mobile_2p"}` starts a Mobile Host (2-Person) party: `max_members` is 2, a third join is 409, and the live stack uses preview-resolution, memory-safe settings. PC/GPU hosting stays the default for larger parties and full-resolution raw stacking. |
| PATCH | `/api/parties/{id}` | Host only. `{"target": {...}}` as above. Posts a system message. 403 for others, 409 on a closed party. |
| GET | `/api/targets/search?q=` | Messier, NGC, IC, common names ("Pleiades"), "NGC7000", "messier 31", or "RA Dec" (decimal degrees or `05h35m17s -05d23m28s`). Offline. |
| GET | `/api/targets/guess?object=&plan=&folder=&filename=` | Suggests a target from a FITS `OBJECT` header, an ASIAIR plan name, a folder or a file name. |
| GET | `/api/parties/current` | Kept for old builds: the caller's most recently joined open party, else one they host, else the newest open party (and, as before, a new vote if none is open). |
| GET/POST/DELETE | `/api/parties/{id}/spectator-link` | Host only. POST creates or returns the unguessable watch token. DELETE revokes it. |
| GET | `/api/spectate/{token}` | Public, read-only live stack status: target, integration, frames, contributor names and rigs. No account. |
| GET | `/watch/{token}` | Public live web view of that stack. `/spectate/{token}` is the same page. |
| GET/POST | `/api/parties/{id}/pins` | Members read live stack pins. Contributors, co-hosts, and the host drop a pin with normalized `(x, y)` in `[0..1]` and a note up to 140 characters. Spectator members are read-only. |
| DELETE | `/api/parties/{id}/pins/{pin_id}` | Author deletes their own pin. Host or co-host can delete any pin. |
| GET | `/api/spectate/{token}/pins` | Public read-only pin list for a valid spectator token. |

Nominations also accept any catalog name now, not only the 26 bundled objects.

## Changing the target: what happens to subs already in

Nothing is moved or deleted. Phone subs live in the party's engine stack, which is aligned on the old
field, so mixing fields would only get the new subs rejected. When the host changes to a different field
(more than 0.7° away), the party's engine stack(s) are *retired*: `party_id` is cleared and
`retired_party_id` + `retired_note` are set in the stack manifest. Their subs, master and credits stay
intact and remain downloadable by the party's members (`previous_stacks` in the party payload lists
them). The next upload creates a fresh stack on the new field. A phone that is mid-upload with an old
build keeps sending to the stack it already picked (the retired one) until it re-joins; those subs are
kept there too. Legacy plate-solved subs stay on their old `targets` row. A small nudge to the same field
retires nothing.

## Catalog data and credit

`backend/app/pipeline/deep_sky.json.gz` is the offline catalog: every NGC and IC object from
OpenNGC (CC BY-SA 4.0), Messier 1–110, Caldwell 1–109, Sharpless, Barnard, LDN, LBN, vdB, Melotte,
Collinder, Arp, Hickson, Abell planetaries and the nearby Abell clusters, plus the common names
amateurs type (Elephant's Trunk, Heart, Soul, and the rest). SIMBAD records are ODbL 1.0.
*This research has made use of the SIMBAD database, operated at CDS, Strasbourg, France*
(Wenger et al. 2000, A&AS 143, 9). Attribution and the rebuild command are in
`backend/app/pipeline/CATALOG.md`. Common names from `catalog.BRIGHT_OBJECTS` are preferred where
both exist. Search ignores spaces, case, hyphens and apostrophes.

A party stores the target RA/Dec and a match radius: half the host rig's field-of-view diagonal
plus a margin (`TARGET_MATCH_SCALE`, `TARGET_MATCH_MARGIN_DEG`; 1.5° when the rig field is unknown).
On ingest, a light whose plate-solve or FITS center (CRVAL or OBJCTRA/OBJCTDEC) is outside that
radius is rejected with “this frame is of a different target” and is not stacked. A mosaic panel,
or a frame with no coordinates, is flagged with its own reason and is not stacked either.

## Database

`parties.target_label VARCHAR(160) NULL` (added in `db.init_db` with `ADD COLUMN IF NOT EXISTS`; old rows
keep NULL and show the winning nomination's name).

## Phase 2 access, vote, and framing

Migration: `backend/migrations/002_phase2_party_access.sql` (applied from `app.db.init_db`).

Visibility is `public`, `invite`, or `unlisted`. Unlisted parties are left out of `GET /api/parties` search and listings. Invite-only joiners wait for the host or a co-host. Terms (voting, acquisition, export) are set before anyone else joins and the joiner accepts them.

Roles are host, co-host, contributor, and spectator. Spectators can view and chat. They cannot upload, download, or publish. Remote control stays off. The ASIAIR stays read-only.

The host can name one or more joined members as co-host (`POST /api/parties/{id}/members/{user_id}/role` with `{"role":"co-host"}`) and demote them the same way. The host stamps `POST /api/parties/{id}/heartbeat`. If that heartbeat is older than `HOST_HEARTBEAT_TIMEOUT_S` (default 45, or the party's `heartbeat_timeout_s`), a co-host can take over automatically or with `POST /api/parties/{id}/failover`. Takeover is idempotent. Co-hosts stay synced through `GET /api/parties/{id}/replica` (party state, target, calibration, stack progress, incoming frames). `POST /api/parties/{id}/replica/resume` keeps already-stacked hashes and does not ask members to rejoin. When the primary host reconnects, `POST /api/parties/{id}/handback` returns control.

A vote is one row per member. Most votes win. A tie uses the scorer's guide score, then the host's pick (`VOTE_WIN_ORDER`). A vetoed candidate cannot win. Before the deadline the leader is labeled leading. After it, the same rule names the winner. The host may veto only with a reason, which is stored and posted in chat.

After the vote, a framing lock records RA/Dec, reference field, rotation, an optional mosaic tile, and planned filters. It is suggested settings, versioned. Later edits are host-only and announced in chat. On target means within 2 arcminutes (`ON_TARGET_ARCMIN`).

Windows: Vote is a sidebar page (`/host/vote`). Party settings opens from the party switcher (`/host/party-settings`), not a sidebar item. Framing lock is Tonight (`/host/tonight`).
