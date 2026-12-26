"""Shareable Party Recap Card: a PNG made when a Star Party closes.

The card shows the final stack, the target, session length, combined integration,
and contributor credits. It never carries emails, site coordinates, or target RA/Dec.
"""

from __future__ import annotations
from .engine.atomic_io import atomic_replace

import io
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy.orm import Session

from .models import Party, Target, User
from .party_access import effective_role, is_active_member

_log = logging.getLogger("starparty.recap")

CARD_WIDTH = 1080
CARD_HEIGHT = 1350
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# Starboard dark aesthetic.
_BG = (8, 15, 28)
_PANEL = (17, 29, 43)
_LINE = (48, 66, 87)
_INK = (242, 246, 252)
_MUTED = (168, 183, 202)
_ACCENT = (33, 220, 232)
_FRAME = (12, 22, 36)

_FONT_CANDIDATES = (
    Path(__file__).resolve().parents[2] / "mobile" / "assets" / "fonts",
    Path("/usr/share/fonts/truetype/inter"),
)


def recap_dir() -> Path:
    raw = os.environ.get("DATA_DIR")
    if raw:
        root = Path(raw)
    else:
        try:
            from .config import get_settings

            root = get_settings().data_dir
        except Exception:
            root = Path("/tmp/stacktogether")
    path = root / "recaps"
    path.mkdir(parents=True, exist_ok=True)
    return path


def recap_path(party_id: int) -> Path:
    return recap_dir() / f"{int(party_id)}.png"


def recap_url(party_id: int) -> str:
    return f"/api/parties/{int(party_id)}/recap.png"


def forget_recap(party_id: int) -> None:
    path = recap_path(party_id)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def party_is_shared(party: Party) -> bool:
    """Public and unlisted parties can be opened with a link. Invite-only stays members-only."""
    visibility = (getattr(party, "visibility", None) or "public").strip().lower()
    return visibility in {"public", "unlisted"}


def may_fetch_recap(db: Session, party: Party, viewer: User | None) -> bool:
    """Party members always. A spectator may fetch when the party is shared."""
    if viewer is None:
        return False
    from .party_logic import party_member

    member = party_member(db, party, viewer)
    if viewer.id == party.host_user_id:
        return True
    if not is_active_member(member):
        return False
    role = effective_role(party, member, viewer.id)
    if role in {"host", "co-host", "contributor"}:
        return True
    if role == "spectator":
        # Spectators can view a shared party. Invite-only spectators who were admitted are members too.
        return party_is_shared(party) or is_active_member(member)
    return False


def _font(name: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for folder in _FONT_CANDIDATES:
        path = folder / name
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default()


def _as_utc(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def format_duration(seconds: float | None) -> str:
    try:
        value = max(0.0, float(seconds or 0))
    except (TypeError, ValueError):
        value = 0.0
    if value < 60:
        return "0 min" if value <= 0 else f"{int(round(value))} s"
    minutes = value / 60.0
    if minutes < 60:
        whole = int(round(minutes))
        return f"{whole} min"
    hours = value / 3600.0
    if hours < 10:
        return f"{hours:.1f} h"
    return f"{hours:.0f} h"


def format_integration(seconds: float | None) -> str:
    try:
        value = max(0.0, float(seconds or 0))
    except (TypeError, ValueError):
        value = 0.0
    hours = value / 3600.0
    if hours >= 1:
        return f"{hours:.1f} h"
    minutes = value / 60.0
    if minutes >= 1:
        return f"{minutes:.0f} min"
    if value > 0:
        return f"{int(round(value))} s"
    return "0 min"


def _clean_text(value, fallback: str = "") -> str:
    text = " ".join(str(value or "").split())
    return text or fallback


def rig_summary(rig) -> str:
    """Name plus a short equipment line. Missing names become 'Unnamed rig'."""
    if not isinstance(rig, dict) or not rig:
        return "Unnamed rig"
    name = _clean_text(rig.get("name"))
    camera = rig.get("camera")
    telescope = rig.get("telescope")
    if isinstance(camera, dict):
        camera = camera.get("model")
    if isinstance(telescope, dict):
        telescope = telescope.get("model")
    camera = _clean_text(camera)
    telescope = _clean_text(telescope)
    parts = [part for part in (name, telescope, camera) if part]
    return " · ".join(parts) if parts else "Unnamed rig"


def _designation_for(label: str | None) -> str | None:
    text = _clean_text(label)
    if not text:
        return None
    try:
        from .pipeline.targets import search

        hits = search(text.split("·")[0].strip() or text)
        if hits:
            designation = _clean_text(hits[0].get("designation"))
            if designation:
                return designation
    except Exception:
        pass
    head = text.split("·")[0].strip()
    return head or None


def _session_bounds(party: Party) -> tuple[datetime | None, datetime | None]:
    start = _as_utc(getattr(party, "session_starts_at", None)) or _as_utc(party.created_at)
    end = _as_utc(party.closed_at) or _as_utc(getattr(party, "session_ends_at", None))
    return start, end


def _date_label(party: Party) -> str:
    start, end = _session_bounds(party)
    stamp = end or start
    if stamp is None:
        return _clean_text(party.night_label, "Star Party")
    return stamp.strftime("%-d %B %Y") if os.name != "nt" else stamp.strftime("%#d %B %Y")


def _duration_seconds(party: Party) -> float:
    start, end = _session_bounds(party)
    if start is None or end is None:
        return 0.0
    return max(0.0, (end - start).total_seconds())


def _open_image(path: Path) -> Image.Image | None:
    try:
        if not path.is_file():
            return None
        with Image.open(path) as im:
            return im.convert("RGB")
    except Exception:
        return None


def _stack_image(db: Session, party: Party) -> Image.Image | None:
    """Final stacked preview, if one exists. Missing frames yield None."""
    try:
        from .leaderboard import party_manifests
        from .engine_routes import stacks_root

        root = stacks_root()
        best = None
        best_subs = -1
        for stack_id, manifest in party_manifests(party.id):
            accepted = int((manifest.get("counts") or {}).get("accepted") or 0)
            folder = root / stack_id / "outputs"
            image = None
            for name in ("display_preview.png", "preview.png", "display_preview.jpg", "preview.jpg", "live_preview.jpg"):
                image = _open_image(folder / name)
                if image is not None:
                    break
            if image is not None and accepted >= best_subs:
                best = image
                best_subs = accepted
        if best is not None:
            return best
    except Exception:
        pass
    try:
        from .storage import get_bytes

        if party.target_id:
            target = db.get(Target, party.target_id)
            key = getattr(target, "preview_key", None) if target is not None else None
            if key:
                data = get_bytes(key)
                with Image.open(io.BytesIO(data)) as im:
                    return im.convert("RGB")
    except Exception:
        pass
    return None


def _safe_members(db: Session, party: Party) -> list[dict]:
    from .party_logic import _party_members_basic

    try:
        return _party_members_basic(db, party)
    except Exception:
        return []


def _member_rigs(db: Session, party: Party) -> dict[int, dict | None]:
    from .rigs_routes import active_rigs, public_rig

    members = _safe_members(db, party)
    out: dict[int, dict | None] = {}
    try:
        rigs = active_rigs(db, [int(row["id"]) for row in members])
    except Exception:
        rigs = {}
    for row in members:
        uid = int(row["id"])
        try:
            out[uid] = public_rig(rigs.get(uid))
        except Exception:
            rig = rigs.get(uid)
            name = ""
            if rig is not None:
                name = _clean_text(getattr(rig, "name", None))
            out[uid] = {"name": name} if name else None
    return out


def _contributions(db: Session, party: Party) -> list[dict]:
    """One credit row per contributor. Usernames only; never emails."""
    from .engine.quality import standings
    from .leaderboard import party_manifests
    members = _safe_members(db, party)
    by_id = {str(row["id"]): row for row in members}
    rigs = _member_rigs(db, party)

    stats: dict[str, dict] = {}
    try:
        manifests = [manifest for _sid, manifest in party_manifests(party.id)]
        for _stack_id, manifest in party_manifests(party.id):
            for sub in (manifest.get("subs") or {}).values():
                if sub.get("status") != "accepted":
                    continue
                mid = str(sub.get("member"))
                row = stats.setdefault(mid, {"frames": 0, "seconds": 0.0, "rig": None})
                row["frames"] += 1
                row["seconds"] += float(((sub.get("header") or {}).get("exptime")) or 0)
                profile = sub.get("rig_profile") if isinstance(sub.get("rig_profile"), dict) else None
                if profile:
                    row["rig"] = profile
        # Prefer leaderboard minutes when ratings exist; keep frame counts from the manifests.
        for ranked in standings(manifests):
            mid = str(ranked.get("member"))
            row = stats.setdefault(mid, {"frames": 0, "seconds": 0.0, "rig": None})
            if ranked.get("subs"):
                row["frames"] = int(ranked["subs"])
            if ranked.get("minutes"):
                row["seconds"] = float(ranked["minutes"]) * 60.0
            if ranked.get("rig") and not row.get("rig"):
                row["rig"] = ranked.get("rig")
    except Exception:
        pass

    credits: list[dict] = []
    seen: set[str] = set()
    ordered_ids = [str(row["id"]) for row in members] + [mid for mid in stats if mid not in {str(r["id"]) for r in members}]
    for mid in ordered_ids:
        if mid in seen:
            continue
        seen.add(mid)
        member = by_id.get(mid) or {}
        user = None
        if mid.isdigit():
            user = db.get(User, int(mid))
        username = _clean_text(member.get("display_name") or (user.display_name if user else None), "Member")
        role = member.get("role") or ""
        tally = stats.get(mid) or {"frames": 0, "seconds": 0.0, "rig": None}
        if role == "spectator" and not tally["frames"]:
            continue
        rig = tally.get("rig") or (rigs.get(int(mid)) if mid.isdigit() else None) or member.get("rig")
        credits.append({
            "username": username,
            "rig": rig_summary(rig),
            "frames": int(tally.get("frames") or 0),
            "integration_s": float(tally.get("seconds") or 0),
            "integration_label": format_integration(tally.get("seconds") or 0),
        })
    credits.sort(key=lambda row: (-row["integration_s"], -row["frames"], row["username"].lower()))
    return credits


def build_card(db: Session, party: Party) -> dict:
    """Display payload for the recap card. No emails, coordinates, or site location."""
    from .party_logic import party_name, party_target_label

    target = db.get(Target, party.target_id) if party.target_id else None
    label = party_target_label(db, party) or (target.name if target is not None else None) or party_name(db, party)
    designation = _designation_for(label)
    contributors = _contributions(db, party)
    frames = sum(row["frames"] for row in contributors)
    integration_s = sum(row["integration_s"] for row in contributors)
    if target is not None and not frames:
        frames = int(target.accepted_count or 0)
        integration_s = float(target.total_exposure or 0)
    duration_s = _duration_seconds(party)
    return {
        "party_id": party.id,
        "party_name": party_name(db, party),
        "target_name": _clean_text(label, "Star Party"),
        "designation": designation,
        "date_label": _date_label(party),
        "duration_s": duration_s,
        "duration_label": format_duration(duration_s),
        "frames": int(frames),
        "integration_s": float(integration_s),
        "integration_label": format_integration(integration_s),
        "contributors": contributors,
        "recap_url": recap_url(party.id),
    }


def _fit_cover(image: Image.Image, width: int, height: int) -> Image.Image:
    src = image.convert("RGB")
    scale = max(width / max(src.width, 1), height / max(src.height, 1))
    resized = src.resize((max(1, int(src.width * scale)), max(1, int(src.height * scale))), Image.Resampling.LANCZOS)
    left = max(0, (resized.width - width) // 2)
    top = max(0, (resized.height - height) // 2)
    return resized.crop((left, top, left + width, top + height))


def _placeholder_stack(width: int, height: int) -> Image.Image:
    image = Image.new("RGB", (width, height), _FRAME)
    draw = ImageDraw.Draw(image)
    font = _font("Inter-Medium.ttf", 28)
    text = "No frames stacked"
    box = draw.textbbox((0, 0), text, font=font)
    tw, th = box[2] - box[0], box[3] - box[1]
    draw.text(((width - tw) / 2, (height - th) / 2), text, font=font, fill=_MUTED)
    return image


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        if draw.textbbox((0, 0), trial, font=font)[2] <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def render_recap_png(card: dict, stack_image: Image.Image | None = None) -> bytes:
    """Draw the recap card. Always returns a valid PNG of CARD_WIDTH x CARD_HEIGHT."""
    canvas = Image.new("RGB", (CARD_WIDTH, CARD_HEIGHT), _BG)
    draw = ImageDraw.Draw(canvas)
    title_font = _font("Inter-ExtraBold.ttf", 28)
    brand_font = _font("Inter-Bold.ttf", 22)
    name_font = _font("Inter-ExtraBold.ttf", 44)
    body_font = _font("Inter-Medium.ttf", 24)
    small_font = _font("Inter-Regular.ttf", 20)
    credit_font = _font("Inter-SemiBold.ttf", 22)
    credit_sub = _font("Inter-Regular.ttf", 18)

    draw.rectangle((0, 0, CARD_WIDTH, 8), fill=_ACCENT)
    draw.text((48, 36), "STAR PARTY", font=brand_font, fill=_ACCENT)
    recap_label = "PARTY RECAP"
    recap_w = draw.textbbox((0, 0), recap_label, font=title_font)[2]
    draw.text((CARD_WIDTH - 48 - recap_w, 34), recap_label, font=title_font, fill=_INK)

    frame_x, frame_y = 48, 92
    frame_w, frame_h = CARD_WIDTH - 96, 560
    draw.rounded_rectangle((frame_x - 8, frame_y - 8, frame_x + frame_w + 8, frame_y + frame_h + 8), radius=18, outline=_ACCENT, width=3)
    draw.rounded_rectangle((frame_x - 2, frame_y - 2, frame_x + frame_w + 2, frame_y + frame_h + 2), radius=14, outline=_LINE, width=2)
    picture = _fit_cover(stack_image, frame_w, frame_h) if stack_image is not None else _placeholder_stack(frame_w, frame_h)
    canvas.paste(picture, (frame_x, frame_y))

    y = frame_y + frame_h + 36
    target = _clean_text(card.get("target_name"), "Star Party")
    for line in _wrap(draw, target, name_font, CARD_WIDTH - 96)[:2]:
        draw.text((48, y), line, font=name_font, fill=_INK)
        y += 52
    designation = _clean_text(card.get("designation"))
    date_label = _clean_text(card.get("date_label"))
    duration = _clean_text(card.get("duration_label"), "0 min")
    meta_bits = [bit for bit in (designation, date_label, f"{duration} session") if bit]
    draw.text((48, y), "  ·  ".join(meta_bits), font=body_font, fill=_MUTED)
    y += 48

    stats_top = y
    draw.rounded_rectangle((48, stats_top, CARD_WIDTH - 48, stats_top + 92), radius=14, fill=_PANEL, outline=_LINE, width=1)
    integ = _clean_text(card.get("integration_label"), format_integration(card.get("integration_s")))
    frames = int(card.get("frames") or 0)
    draw.text((72, stats_top + 16), integ, font=name_font, fill=_ACCENT)
    draw.text((72, stats_top + 62), "combined integration", font=small_font, fill=_MUTED)
    frames_text = f"{frames} frame" if frames == 1 else f"{frames} frames"
    fw = draw.textbbox((0, 0), frames_text, font=name_font)[2]
    draw.text((CARD_WIDTH - 72 - fw, stats_top + 16), frames_text, font=name_font, fill=_INK)
    stacked = "stacked"
    sw = draw.textbbox((0, 0), stacked, font=small_font)[2]
    draw.text((CARD_WIDTH - 72 - sw, stats_top + 62), stacked, font=small_font, fill=_MUTED)
    y = stats_top + 116

    draw.text((48, y), "CONTRIBUTORS", font=brand_font, fill=_ACCENT)
    y += 36
    contributors = list(card.get("contributors") or [])
    max_rows = 6
    shown = contributors[:max_rows]
    leftover = max(0, len(contributors) - max_rows)
    if not shown:
        draw.text((48, y), "No contributor frames yet.", font=body_font, fill=_MUTED)
        y += 32
    for row in shown:
        username = _clean_text(row.get("username"), "Member")
        rig = _clean_text(row.get("rig"), "Unnamed rig")
        frames_n = int(row.get("frames") or 0)
        integ_label = _clean_text(row.get("integration_label"), format_integration(row.get("integration_s")))
        draw.text((48, y), username, font=credit_font, fill=_INK)
        tally = f"{integ_label}  ·  {frames_n} frames"
        tw = draw.textbbox((0, 0), tally, font=credit_font)[2]
        draw.text((CARD_WIDTH - 48 - tw, y), tally, font=credit_font, fill=_ACCENT)
        y += 26
        draw.text((48, y), rig, font=credit_sub, fill=_MUTED)
        y += 30
    if leftover:
        draw.text((48, y), f"+{leftover} more", font=small_font, fill=_MUTED)

    footer = "Star Party  ·  stacked together"
    fw = draw.textbbox((0, 0), footer, font=small_font)[2]
    draw.text(((CARD_WIDTH - fw) / 2, CARD_HEIGHT - 48), footer, font=small_font, fill=_MUTED)
    draw.rectangle((0, CARD_HEIGHT - 8, CARD_WIDTH, CARD_HEIGHT), fill=_ACCENT)

    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    data = out.getvalue()
    if not data.startswith(PNG_MAGIC):
        raise RuntimeError("recap card did not encode as PNG")
    return data


def generate_and_store(db: Session, party: Party) -> bytes:
    card = build_card(db, party)
    png = render_recap_png(card, _stack_image(db, party))
    path = recap_path(party.id)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(png)
    atomic_replace(tmp, path)
    return png


def try_generate_recap(db: Session, party: Party) -> None:
    """Best-effort: closing a party must succeed even if the card cannot be drawn."""
    try:
        generate_and_store(db, party)
    except Exception:
        _log.exception("party recap card failed for party %s", getattr(party, "id", None))


def load_or_generate(db: Session, party: Party) -> bytes:
    path = recap_path(party.id)
    if path.is_file() and path.stat().st_size > 0:
        data = path.read_bytes()
        if data.startswith(PNG_MAGIC):
            return data
    return generate_and_store(db, party)


def public_recap_payload(db: Session, party: Party) -> dict:
    card = build_card(db, party)
    return {
        "party_id": card["party_id"],
        "ready": recap_path(party.id).is_file(),
        "url": recap_url(party.id),
        "target_name": card["target_name"],
        "designation": card["designation"],
        "date_label": card["date_label"],
        "duration_label": card["duration_label"],
        "frames": card["frames"],
        "integration_label": card["integration_label"],
        "contributors": [
            {
                "username": row["username"],
                "rig": row["rig"],
                "frames": row["frames"],
                "integration_label": row["integration_label"],
            }
            for row in card["contributors"]
        ],
    }
