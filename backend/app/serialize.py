from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .engine.channels import CHANNELS
from .models import Sub, Target, TargetMaster, User


def user_public(user: User) -> dict:
    from .bortle import bortle_card

    sky = bortle_card(user)
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "share_consent": user.share_consent,
        "latitude": user.latitude,
        "longitude": user.longitude,
        "bortle": sky["bortle"],
        "bortle_source": sky["source"],
        "bortle_manual": sky["bortle_manual"],
        "sqm": sky["sqm"],
        "sqm_measured_at": sky["sqm_measured_at"],
        "sqm_device": sky["sqm_device"],
        "bortle_location": sky["location"],
        "estimated_sqm": sky["estimated_sqm"],
        "estimated_bortle": sky["estimated_bortle"],
        "bortle_method": sky["method"],
        "class_name": sky["class_name"],
        "nelm": sky["nelm"],
        "sqm_range": sky["sqm_range"],
        "ecosystem_id": getattr(user, "ecosystem_id", None),
        "notification_prefs": {
            "join_requests": True if getattr(user, "notify_join_requests", True) is None else bool(getattr(user, "notify_join_requests", True)),
            "party_reminders": True if getattr(user, "notify_party_reminders", True) is None else bool(getattr(user, "notify_party_reminders", True)),
            "stalled_rigs": True if getattr(user, "notify_stalled_rigs", True) is None else bool(getattr(user, "notify_stalled_rigs", True)),
        },
    }


def sub_public(db: Session, sub: Sub) -> dict:
    owner = db.get(User, sub.user_id)
    return {
        "id": sub.id,
        "filename": sub.filename,
        "status": sub.status,
        "reject_reason": sub.reject_reason,
        "flags": [flag for flag in (sub.flags or "").split(",") if flag],
        "exptime": sub.exptime,
        "filter": sub.filter_name,
        "channel": sub.channel,
        "star_count": sub.star_count,
        "fwhm_arcsec": sub.fwhm_arcsec,
        "fwhm_px": sub.fwhm_px,
        "eccentricity": sub.eccentricity,
        "background": sub.background,
        "weight": sub.weight,
        "downweight_note": sub.downweight_note,
        "ra": sub.ra,
        "dec": sub.dec,
        "pixscale": sub.pixscale,
        "rotation": sub.rotation,
        "solved_by": sub.solved_by,
        "bayerpat": sub.bayerpat,
        "filter": sub.filter_name,
        "instrument": sub.instrument,
        "is_mono": sub.is_mono,
        "display_name": owner.display_name if owner else "Unknown",
        "target_id": sub.target_id,
        "created_at": sub.created_at.isoformat() if sub.created_at else None,
        "integrated": sub.integrated_at is not None,
        "purged": sub.purged_at is not None,
        "error": sub.error,
    }


def contributors(db: Session, target_id: int) -> list[dict]:
    rows = db.execute(
        select(User.display_name, func.count(Sub.id), func.coalesce(func.sum(Sub.exptime), 0.0))
        .join(Sub, Sub.user_id == User.id)
        .where(Sub.target_id == target_id, Sub.status == "accepted")
        .group_by(User.id)
        .order_by(func.sum(Sub.exptime).desc())
    ).all()
    return [
        {"display_name": name, "sub_count": int(count), "exposure_s": float(exposure)}
        for name, count, exposure in rows
    ]


def target_public(db: Session, target: Target) -> dict:
    people = contributors(db, target.id)
    return {
        "id": target.id,
        "name": target.name,
        "name_source": target.name_source,
        "center_ra": target.center_ra,
        "center_dec": target.center_dec,
        "accepted_count": target.accepted_count,
        "rejected_count": target.rejected_count,
        "total_exposure": target.total_exposure,
        "snr": target.snr,
        "stack_version": target.stack_version,
        "status": target.status,
        "updated_at": target.updated_at.isoformat() if target.updated_at else None,
        "stacked_at": target.stacked_at.isoformat() if target.stacked_at else None,
        "contributor_count": len(people),
        "preview_url": f"/api/targets/{target.id}/preview.png?v={target.stack_version}" if target.preview_key else None,
        "master_url": f"/api/targets/{target.id}/master.fits" if target.master_key else None,
        "masters": target_masters(db, target),
    }


def target_masters(db: Session, target: Target) -> list[dict]:
    """Per-filter master tabs (color, L, R, G, B, Ha, OIII, SII); channels without subs are empty."""
    rows = {row.channel: row for row in db.scalars(select(TargetMaster).where(TargetMaster.target_id == target.id)).all()}
    out = []
    for ch in CHANNELS + tuple(c for c in rows if c not in CHANNELS):
        row = rows.get(ch)
        out.append({
            "channel": ch,
            "subs": row.sub_count if row else 0,
            "exposure_s": row.total_exposure if row else 0.0,
            "contributor_count": row.contributor_count if row else 0,
            "snr": row.snr if row else None,
            "empty": row is None,
            "preview_url": f"/api/targets/{target.id}/masters/{ch}/preview.png?v={row.stack_version}" if row and row.preview_key else None,
            "master_url": f"/api/targets/{target.id}/masters/{ch}/master.fits" if row and row.master_key else None,
        })
    return out
