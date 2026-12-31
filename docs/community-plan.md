# Community feed plan

This batch ships a polished Community tab with clearly labeled sample posts, a detail view that loads real party session credits when a party id is available, and a local “Post to Community?” draft at the end of a session. The full public feed is not in this PR.

## Why the full feature did not land here

Star Party already has object storage (S3-compatible, used for rig photos) and party-level message reporting. It does not have community posts, likes, image variants, or a moderation queue. Adding those cleanly needs schema, upload processing, abuse handling, and retention rules. That is a separate change from the Connect / Live / Calibration batch.

## What the full backend needs

### Tables

- `community_posts`: id, author_user_id, party_id, target_label, caption, image_key, thumb_key, category, like_count, status (`pending` | `published` | `hidden` | `removed`), created_at, published_at
- `community_likes`: post_id, user_id, created_at, unique(post_id, user_id)
- `community_credits`: post_id, user_id, display_name, rig_name, subs, integration_s
- `community_reports`: post_id, reporter_user_id, reason, created_at, resolved_at

Credits should be snapshotted at post time from the party member list and stack contribution rows so later rig edits do not rewrite history.

### Storage

Reuse `backend/app/storage.py` and the existing bucket. Store originals under `community/{post_id}/original.jpg` and thumbs under `community/{post_id}/thumb.jpg`, the same pattern as `rig_photos/…`. Strip EXIF GPS before publish. Cap upload size and reject non-image payloads.

### Endpoints

- `GET /api/community/posts?sort=top|new&category=`
- `GET /api/community/posts/{id}` including credits, party name, date, integration, frame counts
- `POST /api/community/posts` multipart image + party_id + caption; host or session creator only; party must be closed
- `POST /api/community/posts/{id}/like` and `DELETE` to unlike
- `POST /api/community/posts/{id}/report`
- Admin hide/remove routes next to the existing admin party tools

### Moderation

Reuse the party chat report idea: members can report, hosts cannot self-report, repeated reports hide the post pending review. Add a simple admin list. Do not auto-publish until the image scan and report checks pass if the club wants a queue; otherwise publish immediately and hide on report threshold.

### Effort

Schema + migrations, upload/resize, four to six routes, mobile composer, and moderation is a focused backend slice plus UI. It is larger than a stub and should land on its own branch with storage tests.

## This batch

- Sample feed labeled SAMPLE
- Detail credits from `GET /api/parties/{id}` when a sample or draft names a party
- Local draft key `sp-community-draft`
- No public image upload
