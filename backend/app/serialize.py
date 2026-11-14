from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Sub, Target, User


def user_public(user: User) -> dict:
    return {"id": user.id, "email": user.email, "display_name": user.display_name, "share_consent": user.share_consent}


def sub_public(db: Session, sub: Sub) -> dict:
    owner = db.get(User, sub.user_id)
    return {
        "id": sub.id,
        "filename": sub.filename,
        "status": sub.status,
        "reject_reason": sub.reject_reason,
        "flags": [flag for flag in (sub.flags or "").split(",") if flag],
        "exptime": sub.exptime,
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
    }
