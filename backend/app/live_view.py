"""Live-room view selection. Images still come from the existing stack routes.

Personal images need a rig, a filter and a channel. A missing party accumulator
is reported with X-Party-View-Fallback: current-stack and the current stack is
what the client shows. This module does not read or write stack files.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from urllib.parse import quote

from .engine.sky import corners, project

VIEWS = ("global", "personal", "coverage")
STALE_AFTER_S = 120


def view_request(
    stack_id: str,
    view: str,
    *,
    rig: str | None = None,
    filter_name: str | None = None,
    channel: str | None = None,
    processed: bool = False,
    enhance_url: str | None = None,
) -> dict:
    if view not in VIEWS:
        raise ValueError("view is global, personal or coverage")
    if processed:
        if not enhance_url:
            return {"ready": False, "url": None, "processed": True, "reason": "not-processed"}
        return {"ready": True, "url": enhance_url, "processed": True, "reason": None}
    if view == "personal" and not (rig and filter_name and channel):
        return {
            "ready": False,
            "url": f"/api/stacks/{stack_id}/views/personal",
            "processed": False,
            "reason": "select-rig-filter-channel",
        }
    query = ""
    if view == "personal":
        query = "?format=png&rig={}&filter={}&channel={}".format(
            quote(str(rig), safe=""), quote(str(filter_name), safe=""), quote(str(channel), safe=""),
        )
    return {
        "ready": True,
        "url": f"/api/stacks/{stack_id}/views/{view}{query}",
        "processed": False,
        "reason": None,
    }


def interpret_view(status: int, content_type: str | None, fallback: str | None, detail: str = "") -> dict:
    """What the client should do with one view response."""
    using_fallback = (fallback or "") == "current-stack"
    text = detail or ""
    if status == 403:
        return {"ok": False, "permission": False, "fallback": using_fallback, "unavailable": False,
                "catalog": False, "message": "Join this party to see this view."}
    if status == 404 or "unavailable" in text.lower():
        return {"ok": False, "permission": True, "fallback": using_fallback, "unavailable": True,
                "catalog": False, "message": "Registered frames are unavailable."}
    if status == 422:
        return {"ok": False, "permission": True, "fallback": using_fallback, "unavailable": False,
                "catalog": False, "message": "Select a rig, filter and channel."}
    kind = (content_type or "").split(";")[0].strip().lower()
    if status == 200 and kind == "application/json":
        return {"ok": True, "permission": True, "fallback": using_fallback, "unavailable": False,
                "catalog": True, "message": "Showing the current stack." if using_fallback else None}
    if status == 200 and kind.startswith("image/"):
        return {"ok": True, "permission": True, "fallback": using_fallback, "unavailable": False,
                "catalog": False, "message": "Showing the current stack." if using_fallback else None}
    return {"ok": False, "permission": True, "fallback": using_fallback, "unavailable": False,
            "catalog": False, "message": "The view could not be loaded."}


def keep_revision(shown: int | None, incoming: int | None) -> bool:
    """A live image never steps backwards when a newer revision is already on screen."""
    if incoming is None:
        return False
    if shown is None:
        return True
    return int(incoming) >= int(shown)


def telemetry_stale(preview: dict | None, now: datetime | None = None) -> bool:
    if not preview:
        return True
    age = preview.get("age_s")
    if isinstance(age, (int, float)) and age > STALE_AFTER_S:
        return True
    stamp = preview.get("updated_at")
    if not stamp:
        return age is None
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    try:
        updated = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return True
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return (now - updated).total_seconds() > STALE_AFTER_S


def calibration_marks(calibration: dict | None, autocal: dict | None) -> list[str]:
    """Auto-calibrated and real-calibration badges for one member rig."""
    flags = calibration or {}
    real = bool(flags.get("flat")) and bool(flags.get("dark") or flags.get("bias") or flags.get("darkflat"))
    marks = []
    if (autocal or {}).get("active"):
        marks.append("Auto-calibrated")
    if real or (calibration or {}).get("status") == "calibrated":
        marks.append("Real calibration")
    return marks


def frame_pixels(
    frame_corners: list[tuple[float, float]],
    ra0: float,
    dec0: float,
    width: float,
    height: float,
    field_w_deg: float,
    field_h_deg: float,
    pa_deg: float = 0.0,
) -> list[tuple[float, float]]:
    """Map RA/Dec corners onto an image. East is left and north is up at PA 0.

    ``pa_deg`` is the image-up axis, east of north, matching engine.sky.corners.
    """
    if field_w_deg <= 0 or field_h_deg <= 0 or width <= 0 or height <= 0:
        return []
    angle = math.radians(pa_deg)
    right = (-math.cos(angle), math.sin(angle))
    up = (math.sin(angle), math.cos(angle))
    points = []
    for ra, dec in frame_corners:
        xi, eta = project(ra, dec, ra0, dec0)
        along_right = xi * right[0] + eta * right[1]
        along_up = xi * up[0] + eta * up[1]
        x = width / 2 + along_right / (field_w_deg / 2) * (width / 2)
        y = height / 2 - along_up / (field_h_deg / 2) * (height / 2)
        points.append((x, y))
    return points


def centered_frame_corners(ra: float, dec: float, pa_deg: float, width_deg: float, height_deg: float):
    return corners(ra, dec, pa_deg, width_deg, height_deg)


_MOSAIC = re.compile(r"^\s*(\d+)\s*[x×]\s*(\d+)\s*$", re.I)


def mosaic_panels(spec: str | None, width_deg: float, height_deg: float) -> list[dict]:
    """Tangent-plane offsets for a mosaic such as '2x2'. One labeled panel if the text is free-form."""
    if spec is None or not str(spec).strip():
        return []
    text = str(spec).strip()
    match = _MOSAIC.match(text)
    if not match:
        return [{"column": 0, "row": 0, "d_xi_deg": 0.0, "d_eta_deg": 0.0, "label": text}]
    cols = max(1, min(int(match.group(1)), 8))
    rows = max(1, min(int(match.group(2)), 8))
    panels = []
    for row in range(rows):
        for col in range(cols):
            panels.append({
                "column": col,
                "row": row,
                "d_xi_deg": (col - (cols - 1) / 2) * width_deg,
                "d_eta_deg": ((rows - 1) / 2 - row) * height_deg,
                "label": f"{row * cols + col + 1}/{cols * rows}",
            })
    return panels
