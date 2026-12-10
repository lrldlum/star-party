"""Solve, score, group, and stack. The worker is the only caller."""

from __future__ import annotations

import io
import logging
from datetime import datetime, timedelta, timezone

import httpx
import numpy as np
from PIL import Image
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .config import get_settings
from .engine.channels import CHANNELS, COLOR, OTHER, classify_sub
from .models import Follow, Job, Notification, PushToken, Sub, Target, TargetMaster, User, utcnow
from .pipeline.grouping import angular_separation_deg, symmetric_overlap
from .pipeline.naming import resolve_name
from .pipeline.platesolve import wcs_from_text
from .pipeline.prepare import Prepared, prepare_fits
from .pipeline.stack import StackResult, stack_channels, stretch_preview, write_master_fits
from .storage import delete_key, get_bytes, put_bytes

log = logging.getLogger("stacktogether")


class Frame:
    def __init__(self, rgb, wcs, weight, is_mono, fwhm_arcsec, flags):
        self.rgb = rgb
        self.wcs = wcs
        self.weight = weight
        self.is_mono = is_mono
        self.fwhm_arcsec = fwhm_arcsec
        self.flags = list(flags)
        self.downweight_note = None

    @property
    def shape(self):
        return tuple(self.rgb.shape[:2])


def enqueue(db: Session, kind: str, *, sub_id: int | None = None, target_id: int | None = None, delay: float = 0) -> None:
    if kind == "stack" and target_id is not None:
        existing = db.scalar(
            select(Job).where(Job.kind == "stack", Job.target_id == target_id, Job.status.in_(("pending", "running")))
        )
        if existing:
            target = db.get(Target, target_id)
            if target:
                target.restack_needed = True
            return
    db.add(
        Job(
            kind=kind,
            sub_id=sub_id,
            target_id=target_id,
            status="pending",
            run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
        )
    )


def claim_job(db: Session) -> Job | None:
    row = db.execute(
        text(
            """
            UPDATE jobs SET status='running', started_at=NOW(), attempts=attempts+1
            WHERE id = (
                SELECT id FROM jobs
                WHERE status='pending' AND run_after <= NOW()
                ORDER BY id
                FOR UPDATE SKIP LOCKED
                LIMIT 1
            )
            RETURNING id
            """
        )
    ).first()
    if not row:
        db.rollback()
        return None
    db.commit()
    return db.get(Job, row[0])


def _cache_path(sub_id: int):
    return get_settings().cache_dir / f"{sub_id}.npz"


def _apply_prepared(sub: Sub, prepared: Prepared) -> None:
    sub.status = prepared.status
    sub.reject_reason = prepared.reason
    sub.flags = ",".join(prepared.flags)
    sub.exptime = prepared.exptime
    sub.is_mono = prepared.is_mono
    sub.ra = prepared.ra
    sub.dec = prepared.dec
    sub.pixscale = prepared.pixscale
    sub.rotation = prepared.rotation
    sub.solved_by = prepared.solved_by
    sub.wcs_header = prepared.wcs_text
    sub.star_count = prepared.star_count
    sub.fwhm_px = prepared.fwhm_px
    sub.fwhm_arcsec = prepared.fwhm_arcsec
    sub.eccentricity = prepared.eccentricity
    sub.background = prepared.background
    sub.rms = prepared.rms
    sub.snr = prepared.snr
    sub.weight = prepared.weight
    info = prepared.info or {}
    sub.gain = info.get("gain")
    sub.filter_name = info.get("filter")
    sub.bayerpat = info.get("bayerpat")
    sub.instrument = info.get("instrument")
    sub.object_name_header = info.get("object")
    sub.imagetyp = info.get("imagetyp")
    sub.channel = classify_sub(sub.filter_name, is_cfa=not prepared.is_mono)
    if prepared.rgb is not None:
        sub.height, sub.width = prepared.rgb.shape[:2]
    if prepared.status == "failed":
        sub.error = prepared.reason


def _match_target(db: Session, prepared: Prepared) -> Target | None:
    rows = db.scalars(select(Sub).where(Sub.status.in_(("accepted", "rejected")), Sub.wcs_header.is_not(None))).all()
    best_id = None
    best = 0.0
    for other in rows:
        try:
            other_wcs = wcs_from_text(other.wcs_header)
        except Exception:
            continue
        score = symmetric_overlap(prepared.wcs, prepared.shape, other_wcs, (other.height or 1, other.width or 1))
        if score >= 0.30 and score > best and other.target_id:
            best = score
            best_id = other.target_id
    return db.get(Target, best_id) if best_id else None


def _save_thumb(sub: Sub, rgb: np.ndarray) -> None:
    preview = stretch_preview(rgb)
    image = Image.fromarray(preview, mode="RGB")
    image.thumbnail((360, 240))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    key = f"thumbs/{sub.id}.png"
    put_bytes(key, buffer.getvalue(), "image/png")
    sub.thumb_key = key


def solve_sub(db: Session, sub_id: int) -> None:
    sub = db.get(Sub, sub_id)
    if sub is None:
        return
    sub.status = "solving"
    db.commit()
    settings = get_settings()
    local = settings.spool_dir / f"sub-{sub.id}.fits"
    local.write_bytes(get_bytes(sub.object_key))
    prepared = prepare_fits(local, settings.index_dir)
    _apply_prepared(sub, prepared)
    if prepared.rgb is not None:
        try:
            _save_thumb(sub, prepared.rgb)
        except Exception:
            log.exception("thumbnail failed for sub %s", sub.id)
    if prepared.wcs is not None and prepared.status in {"accepted", "rejected"}:
        from .party_logic import live_party_target

        target = live_party_target(db, prepared.ra, prepared.dec) or _match_target(db, prepared)
        if target is None:
            name, source = resolve_name(prepared.ra, prepared.dec, simbad=settings.simbad_enabled)
            target = Target(
                name=name,
                name_source=source,
                center_ra=prepared.ra,
                center_dec=prepared.dec,
                status="collecting",
            )
            db.add(target)
            db.flush()
        sub.target_id = target.id
        already = db.scalar(select(Follow).where(Follow.user_id == sub.user_id, Follow.target_id == target.id))
        if already is None:
            db.add(Follow(user_id=sub.user_id, target_id=target.id))
        if prepared.status == "accepted" and prepared.rgb is not None:
            np.savez_compressed(_cache_path(sub.id), rgb=prepared.rgb.astype(np.float32))
            enqueue(db, "stack", target_id=target.id, delay=settings.stack_debounce_sec)
    db.commit()
    try:
        local.unlink()
    except OSError:
        pass


def _load_frame(sub: Sub) -> Frame | None:
    path = _cache_path(sub.id)
    if not path.exists() or not sub.wcs_header:
        return None
    rgb = np.load(path)["rgb"]
    return Frame(
        rgb=rgb,
        wcs=wcs_from_text(sub.wcs_header),
        weight=sub.weight or 0,
        is_mono=sub.is_mono,
        fwhm_arcsec=sub.fwhm_arcsec or 0,
        flags=[flag for flag in (sub.flags or "").split(",") if flag],
    )


def _refresh_target_counts(db: Session, target: Target) -> None:
    accepted = db.scalars(select(Sub).where(Sub.target_id == target.id, Sub.status == "accepted")).all()
    rejected = db.scalar(select(func.count()).select_from(Sub).where(Sub.target_id == target.id, Sub.status == "rejected"))
    target.accepted_count = len(accepted)
    target.rejected_count = int(rejected or 0)
    target.total_exposure = float(sum(sub.exptime or 0 for sub in accepted))
    if accepted:
        target.center_ra = float(np.mean([sub.ra for sub in accepted if sub.ra is not None]))
        target.center_dec = float(np.mean([sub.dec for sub in accepted if sub.dec is not None]))
        name, source = resolve_name(target.center_ra, target.center_dec, simbad=False)
        if source == "bundled catalog":
            target.name = name
            target.name_source = source


def _notify(db: Session, target: Target) -> None:
    user_ids = set(db.scalars(select(Sub.user_id).where(Sub.target_id == target.id)).all())
    user_ids.update(db.scalars(select(Follow.user_id).where(Follow.target_id == target.id)).all())
    minutes = target.total_exposure / 60.0
    title = f"{target.name} master updated"
    body = f"{target.accepted_count} subs · {minutes:.0f} min integration · version {target.stack_version}"
    messages = []
    for user_id in user_ids:
        db.add(Notification(user_id=user_id, target_id=target.id, title=title, body=body))
        for token in db.scalars(select(PushToken).where(PushToken.user_id == user_id)).all():
            messages.append(
                {
                    "to": token.token,
                    "title": title,
                    "body": body,
                    "data": {"targetId": target.id, "version": target.stack_version},
                    "sound": "default",
                }
            )
    if not messages:
        return
    try:
        httpx.post("https://exp.host/--/api/v2/push/send", json=messages, timeout=8.0)
    except Exception:
        log.info("expo push skipped (%s messages)", len(messages))


def stack_target(db: Session, target_id: int) -> None:
    target = db.get(Target, target_id)
    if target is None:
        return
    pending_solves = db.scalar(
        select(func.count()).select_from(Job).where(Job.kind == "solve", Job.status.in_(("pending", "running")))
    )
    if pending_solves:
        target.restack_needed = True
        enqueue(db, "stack", target_id=target.id, delay=get_settings().stack_debounce_sec)
        db.commit()
        return
    subs = db.scalars(select(Sub).where(Sub.target_id == target.id, Sub.status == "accepted")).all()
    frames = []
    used = []
    for sub in subs:
        frame = _load_frame(sub)
        if frame is None or frame.weight <= 0:
            continue
        frames.append(frame)
        used.append(sub)
    if not frames:
        _refresh_target_counts(db, target)
        target.status = "collecting"
        db.commit()
        return
    target.status = "stacking"
    db.commit()
    # One master per filter (color for OSC, L/R/G/B/Ha/OIII/SII for mono), all on one grid.
    by_channel: dict[str, list] = {}
    subs_by_channel: dict[str, list] = {}
    for sub, frame in zip(used, frames):
        ch = sub.channel or classify_sub(sub.filter_name, is_cfa=not sub.is_mono)
        by_channel.setdefault(ch, []).append(frame)
        subs_by_channel.setdefault(ch, []).append(sub)
    results, _grid = stack_channels(by_channel, max_edge=get_settings().stack_max_edge)
    for sub, frame in zip(used, frames):
        if frame.downweight_note:
            sub.downweight_note = frame.downweight_note
            flags = set(filter(None, (sub.flags or "").split(",")))
            flags.update(frame.flags)
            sub.flags = ",".join(sorted(flags))
    version = target.stack_version + 1
    settings = get_settings()
    order = list(CHANNELS) + [OTHER]
    primary = next(ch for ch in order if ch in results)
    now = utcnow()
    keys: dict[str, tuple[str, str]] = {}
    for ch in order:
        if ch not in results:
            continue
        result: StackResult = results[ch]
        ch_subs = subs_by_channel[ch]
        contributors = []
        for user_id in sorted({sub.user_id for sub in ch_subs}):
            user = db.get(User, user_id)
            if user:
                contributors.append(user.display_name)
        master_path = settings.spool_dir / f"master-{target.id}-{ch}.fits"
        exposure = float(sum(sub.exptime or 0 for sub in ch_subs))
        write_master_fits(master_path, result, name=target.name, exposure=exposure, count=len(ch_subs),
                          contributors=contributors, filter_name="OSC" if ch == COLOR else ch)
        master_key = f"masters/{target.id}/v{version}.fits" if ch == primary else f"masters/{target.id}/{ch}/v{version}.fits"
        put_bytes(master_key, master_path.read_bytes(), "application/fits")
        preview = stretch_preview(result.data)
        png = io.BytesIO()
        Image.fromarray(preview, mode="RGB" if preview.ndim == 3 else "L").save(png, format="PNG")
        preview_key = f"previews/{target.id}/v{version}.png" if ch == primary else f"previews/{target.id}/{ch}/v{version}.png"
        put_bytes(preview_key, png.getvalue(), "image/png")
        keys[ch] = (master_key, preview_key)
        row = db.scalar(select(TargetMaster).where(TargetMaster.target_id == target.id, TargetMaster.channel == ch))
        if row is None:
            row = TargetMaster(target_id=target.id, channel=ch)
            db.add(row)
        row.master_key, row.preview_key = master_key, preview_key
        row.sub_count, row.total_exposure = len(ch_subs), exposure
        row.contributor_count = len(contributors)
        row.snr = float(result.snr)
        row.stack_version = version
        row.updated_at = now
        try:
            master_path.unlink()
        except OSError:
            pass
    for row in db.scalars(select(TargetMaster).where(TargetMaster.target_id == target.id)).all():
        if row.channel not in results:  # all of that filter's subs were withdrawn or rejected
            db.delete(row)
    master_key, preview_key = keys[primary]
    result = results[primary]
    if target.preview_key and target.preview_key != preview_key:
        target.previous_preview_key = target.preview_key
    target.master_key = master_key
    target.preview_key = preview_key
    target.stack_version = version
    target.snr = float(result.snr)
    target.status = "live"
    target.stacked_at = now
    target.updated_at = now
    for sub in used:
        sub.integrated_at = now
    _refresh_target_counts(db, target)
    from .party_logic import note_master_updated

    from .party_thumbnails import schedule_target

    party_ids = note_master_updated(db, target)
    target_id = target.id
    _notify(db, target)
    again = target.restack_needed
    target.restack_needed = False
    db.commit()
    for party_id in party_ids:
        schedule_target(party_id, target_id, version, preview_key)
    if again:
        enqueue(db, "stack", target_id=target.id, delay=settings.stack_debounce_sec)
        db.commit()


def retain_old_subs(db: Session) -> int:
    """Drop raw subs from object storage N days after they joined a master."""
    settings = get_settings()
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.retention_days)
    rows = db.scalars(
        select(Sub).where(Sub.integrated_at.is_not(None), Sub.integrated_at < cutoff, Sub.purged_at.is_(None))
    ).all()
    removed = 0
    for sub in rows:
        if sub.object_key:
            try:
                delete_key(sub.object_key)
            except Exception:
                log.exception("could not delete %s", sub.object_key)
                continue
        cache = _cache_path(sub.id)
        if cache.exists():
            cache.unlink()
        sub.purged_at = utcnow()
        sub.object_key = ""
        removed += 1
    db.commit()
    return removed


def run_job(db: Session, job: Job) -> None:
    try:
        if job.kind == "solve" and job.sub_id:
            solve_sub(db, job.sub_id)
        elif job.kind == "stack" and job.target_id:
            stack_target(db, job.target_id)
        elif job.kind == "retain":
            retain_old_subs(db)
        job.status = "done"
        job.finished_at = utcnow()
        db.commit()
    except Exception as exc:
        log.exception("job %s failed", job.id)
        db.rollback()
        failed = db.get(Job, job.id)
        if failed:
            failed.status = "error"
            failed.error = str(exc)[:2000]
            failed.finished_at = utcnow()
            if failed.kind == "stack" and failed.target_id:
                target = db.get(Target, failed.target_id)
                if target and target.status == "stacking":
                    target.status = "collecting"
            if failed.kind == "solve" and failed.sub_id:
                sub = db.get(Sub, failed.sub_id)
                if sub and sub.status in {"queued", "solving"}:
                    sub.status = "failed"
                    sub.error = str(exc)[:500]
            db.commit()
