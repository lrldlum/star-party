# Community feed plan

This batch ships a labeled SAMPLE image feed, a detail view with tagged members, a Me → Tagged in section, and a local end-of-session draft. The public backend is not in this PR.

## Owner data model

When someone posts a finished image, every party member is tagged automatically. The post appears on the feed and on each tagged member's profile, not only the poster's.

### `community_posts`

| column | notes |
| --- | --- |
| id | primary key |
| party_id | the session the image came from |
| poster_user_id | who uploaded the processed image |
| image | object-storage key for the posted image |
| target | target name snapshotted at post time |
| integration | total integration seconds snapshotted at post time |
| created_at | post time |

Also store thumb key, caption, category, like_count, and status (`pending` / `published` / `hidden`) when the live feed ships.

### `community_post_members`

Auto-populated from the party roster at post time. Later rig edits must not rewrite history.

| column | notes |
| --- | --- |
| post_id | parent post |
| user_id | tagged member |
| role | host, co-host, or contributor |
| contribution | JSON: `{ rig, subs, integration }` |

Unique `(post_id, user_id)`. Profile "Tagged in" is `community_post_members` joined to published posts.

### Likes

`community_likes`: `post_id`, `user_id`, `created_at`, unique `(post_id, user_id)`.

## Storage and moderation

Reuse `backend/app/storage.py`. Store `community/{post_id}/original.jpg` and `thumb.jpg`. Strip GPS EXIF. Members can report a post; repeated reports hide it pending review.

## Endpoints for the full feature

- `GET /api/community/posts?sort=top|new&category=`
- `GET /api/community/posts/{id}` including `community_post_members`
- `GET /api/me/community/tagged` for the profile section
- `POST /api/community/posts` — host or creator, closed party, image upload; server writes one `community_post_members` row per roster member
- `POST` / `DELETE /api/community/posts/{id}/like`
- `POST /api/community/posts/{id}/report`

## This batch

- SAMPLE image feed using Star Party demo stacks
- Detail credits from the sample `community_post_members` snapshot
- Me → Tagged in lists those sample posts
- Local draft key `sp-community-draft`
