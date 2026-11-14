# Architecture

StackTogether keeps three kinds of state apart.

## Object storage

Raw subs, stretched previews, and 32-bit master FITS live in S3-compatible object storage.

- Locally, `docker compose` runs [Chainguard's MinIO image](https://images.chainguard.dev/directory/image/minio/overview) (`cgr.dev/chainguard/minio`). The MinIO community edition no longer publishes an anonymous Docker Hub or Quay image, so this is the MinIO server build that still pulls without an account. The API is the same: path-style S3 on port 9000, console on 9001.
- In production, point `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, and `S3_BUCKET` at AWS S3, Cloudflare R2, or any other S3 API. No code change.

Keys:

| Object | Key |
| --- | --- |
| Raw calibrated light | `subs/<sha256>.fits` |
| Master, one generation | `masters/<target>/v<n>.fits` |
| Stretched preview | `previews/<target>/v<n>.png` |
| Sub thumbnail | `thumbs/<sub>.png` |

Identical bytes are stored once. A second upload of the same hash is credited as a duplicate and is not stacked twice.

## Postgres

Users, devices, pairing codes, targets, sub metadata, quality scores, weights, jobs, follows, push tokens, and notifications live in Postgres. The worker claims jobs with `FOR UPDATE SKIP LOCKED`, so a second worker can be added later without double-solving.

A sub row remembers RA/Dec, pixel scale, rotation, solver (`astrometry.net` or `header`), star count, FWHM, eccentricity, background, the accept/reject call, and the exposure used for the contributor total. The pixel bytes themselves are not in Postgres.

## What is kept

`RETENTION_DAYS` (default **14**) is how long a raw sub stays in object storage after it has been integrated into a master. The worker deletes the object and the on-disk solve cache, and sets `purged_at`. The metadata row stays, so the contributor list and the quality table still make sense.

Masters and their previews are kept. There is no expiry on a stacked FITS.

## What a night costs

The ASI2600MC Pro writes 6248×4176 at 16 bits ([ZWO ASI2600 manual](https://i.zwoastro.com/zwo-website/manuals/ZWO_ASI2600_Manual_EN.pdf)). One uncompressed light is 6248 × 4176 × 2 = 52,183,296 bytes, about **49.8 MiB**. Call it **50 MB** with the small JPEG preview ZWO also writes.

**1,000 subs ≈ 50 GB** of raw FITS.

Public list prices move, so treat this as a sketch, not a quote:

| Store | Rough monthly cost for 50 GB | Egress |
| --- | --- | --- |
| S3 Standard (about $0.023/GB-month) | about $1.15 | about $0.09/GB out |
| Cloudflare R2 (about $0.015/GB-month) | about $0.75 | no egress fee on the usual plan |

PUT traffic for 1,000 objects is noise next to the storage line. A full-resolution float32 RGB master of a 2600MC frame is 6248 × 4176 × 3 × 4 ≈ **313 MB**. A hundred of those, kept forever, is about 31 GB, so another half-dollar to a dollar a month. Previews are a couple of megabytes each.

If raw subs are deleted 14 days after they join a master, steady-state raw storage is "whatever arrived in the last two weeks", not the lifetime of the project. Masters dominate only if you keep every field at full resolution forever.

The default stack canvas is capped with `STACK_MAX_EDGE` (1600 in the compose file) so a laptop can restack while people are still imaging. Set it to `0` to disable the cap when you want the native plate scale of the finest rig. That is also when the 313 MB figure applies. A capped master is much smaller.

## Pipeline

1. Upload (phone, website drop, or the bridge) stores the FITS and enqueues a solve job.
2. The worker debayers `BAYERPAT` when it is present, scores stars, and plate-solves with `solve-field`, using RA/Dec and the scale implied by `FOCALLEN` and `XPIXSZ` as hints. A complete WCS already in the header is trusted.
3. Solved footprints that overlap by about 30% join one target. The filename and the `OBJECT` card are not used for grouping.
4. Accepted frames are reprojected onto one north-up TAN grid. ADU values are scaled by the pixel-area ratio so a coarser camera is not faint. Weights are exposure over background variance, in surface-brightness units, times a FWHM term. The combine is a winsorized sigma clip.
5. A stretched PNG and a float32 FITS are written back to object storage. Contributors and followers get a notification row, and an Expo push if a token was registered.

Mono or filtered frames (no `BAYERPAT`) are stacked as luminance. Mixing them with one-shot color repeats the luminance into red, green, and blue and is marked on the sub. Per-filter masters are not implemented.

## Processes

`docker compose up` starts Postgres, MinIO, a simulated ASIAIR Samba share, the API, and the worker. The API serves both the website and the JSON the phone uses. Plate solving and stacking happen only in the worker, on CPU.
