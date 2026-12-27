"""Night Emergence time-lapse: keyframe capture during live stacking, then a shareable video.

Snapshots are lightweight JPEGs of the live preview, written with ``atomic_replace``.
The renderer crossfades those frames into a ~15 s clip with a HUD (target, sub count,
integration time) and an ending credit card. ffmpeg H.264 is used when present;
otherwise the module falls back to animated WebP, GIF, or a JPEG frame bundle.
Capture and export never raise into the stacking path.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .atomic_io import atomic_replace, read_json_retry

_log = logging.getLogger("starparty.timelapse")

EARLY_MILESTONES = (1, 2, 3, 5, 10)
LOG_RATIO = 1.26
MAX_KEYFRAMES = 40
KEYFRAME_MAX_EDGE = 1280
JPEG_QUALITY = 82

DEFAULT_DURATION_S = 15.0
DEFAULT_FPS = 24
DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080
CREDIT_HOLD_S = 3.0

_BG = (8, 15, 28)
_PANEL = (17, 29, 43)
_INK = (242, 246, 252)
_MUTED = (168, 183, 202)
_ACCENT = (33, 220, 232)
_HUD_BG = (8, 15, 28, 180)

_FONT_CANDIDATES = (
    Path(__file__).resolve().parents[3] / "mobile" / "assets" / "fonts",
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/truetype/liberation"),
)

_jobs_guard = threading.Lock()
_jobs: dict[str, dict] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    return int(round(_env_float(name, float(default))))


def render_settings() -> dict:
    width = max(320, _env_int("TIMELAPSE_WIDTH", DEFAULT_WIDTH))
    height = max(180, _env_int("TIMELAPSE_HEIGHT", DEFAULT_HEIGHT))
    if width % 2:
        width += 1
    if height % 2:
        height += 1
    fps = max(4, min(30, _env_int("TIMELAPSE_FPS", DEFAULT_FPS)))
    duration = max(1.0, min(30.0, _env_float("TIMELAPSE_DURATION_S", DEFAULT_DURATION_S)))
    return {"width": width, "height": height, "fps": fps, "duration_s": duration}


def timelapse_dir(stack_root: Path) -> Path:
    path = Path(stack_root) / "outputs" / "timelapse"
    path.mkdir(parents=True, exist_ok=True)
    return path


def keyframes_dir(stack_root: Path) -> Path:
    path = timelapse_dir(stack_root) / "keyframes"
    path.mkdir(parents=True, exist_ok=True)
    return path


def index_path(stack_root: Path) -> Path:
    return timelapse_dir(stack_root) / "index.json"


def status_path(stack_root: Path) -> Path:
    return timelapse_dir(stack_root) / "status.json"


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_bytes(data)
        atomic_replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _write_json_atomic(path: Path, payload: dict) -> None:
    _write_bytes_atomic(path, json.dumps(payload, indent=2, sort_keys=True).encode("utf-8"))


def _read_json(path: Path) -> dict:
    try:
        if not path.is_file():
            return {}
        data = read_json_retry(path)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_index(stack_root: Path) -> dict:
    data = _read_json(index_path(stack_root))
    frames = data.get("keyframes")
    if not isinstance(frames, list):
        frames = []
    clean = []
    for row in frames:
        if not isinstance(row, dict):
            continue
        try:
            subs = int(row.get("subs") or 0)
        except (TypeError, ValueError):
            continue
        if subs <= 0:
            continue
        clean.append({
            "subs": subs,
            "integration_s": float(row.get("integration_s") or 0),
            "file": str(row.get("file") or f"{subs:04d}.jpg"),
            "at": row.get("at"),
        })
    clean.sort(key=lambda row: row["subs"])
    return {"keyframes": clean}


def should_capture_keyframe(subs: int, captured: list[int] | tuple[int, ...] | None = None) -> bool:
    """True when this accepted-sub count is on the emergence cadence."""
    try:
        n = int(subs)
    except (TypeError, ValueError):
        return False
    if n <= 0:
        return False
    have = sorted({int(x) for x in (captured or []) if int(x) > 0})
    if n in EARLY_MILESTONES:
        return True
    if not have:
        return True
    last = have[-1]
    if n == last:
        return True
    if n < last:
        return False
    if n & (n - 1) == 0:
        return True
    return (n / last) >= LOG_RATIO


def planned_milestones(final_subs: int) -> list[int]:
    """Cadence from sub #1 through ``final_subs``, always including the last count."""
    n = max(0, int(final_subs or 0))
    captured: list[int] = []
    for i in range(1, n + 1):
        if should_capture_keyframe(i, captured):
            captured.append(i)
    if n > 0 and (not captured or captured[-1] != n):
        captured.append(n)
    return captured


def _prune_keyframes(stack_root: Path, index: dict) -> dict:
    frames = list(index.get("keyframes") or [])
    if len(frames) <= MAX_KEYFRAMES:
        return index
    keep_subs = {frames[0]["subs"], frames[-1]["subs"], *EARLY_MILESTONES}
    extras = [row for row in frames if row["subs"] not in keep_subs]
    drop = len(frames) - MAX_KEYFRAMES
    # Drop evenly through the extras so the emergence stays spaced.
    victims = set()
    if extras and drop > 0:
        step = max(1, len(extras) / drop)
        for i in range(drop):
            victims.add(extras[min(len(extras) - 1, int(i * step))]["subs"])
    kept = []
    folder = keyframes_dir(stack_root)
    for row in frames:
        if row["subs"] in victims and row["subs"] not in keep_subs:
            try:
                (folder / row["file"]).unlink(missing_ok=True)
            except OSError:
                pass
            continue
        kept.append(row)
    # If still over cap, drop remaining extras from the middle.
    while len(kept) > MAX_KEYFRAMES:
        mid = next((row for row in kept[1:-1] if row["subs"] not in EARLY_MILESTONES), None)
        if mid is None:
            mid = kept[1]
        try:
            (folder / mid["file"]).unlink(missing_ok=True)
        except OSError:
            pass
        kept.remove(mid)
    return {"keyframes": kept}


def _stack_counts(session) -> tuple[int, float]:
    ids = []
    try:
        ids = list(session.accepted_ids())
    except Exception:
        ids = [sid for sid, rec in (session.m.get("subs") or {}).items() if rec.get("status") == "accepted"]
    integration = 0.0
    subs = session.m.get("subs") or {}
    for sid in ids:
        rec = subs.get(sid) or {}
        try:
            integration += float(((rec.get("header") or {}).get("exptime")) or 0)
        except (TypeError, ValueError):
            pass
    return len(ids), integration


def _open_preview(stack_root: Path) -> Image.Image | None:
    folder = Path(stack_root) / "outputs"
    for name in ("preview.png", "display_preview.png", "live_preview.jpg", "preview.jpg", "master_share.jpg"):
        path = folder / name
        try:
            if path.is_file():
                with Image.open(path) as im:
                    return im.convert("RGB")
        except Exception:
            continue
    return None


def _save_keyframe_jpeg(image: Image.Image, dest: Path) -> None:
    frame = image.convert("RGB")
    if max(frame.size) > KEYFRAME_MAX_EDGE:
        frame = frame.copy()
        frame.thumbnail((KEYFRAME_MAX_EDGE, KEYFRAME_MAX_EDGE), Image.LANCZOS)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        frame.save(tmp, "JPEG", quality=JPEG_QUALITY, optimize=True)
        atomic_replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def capture_keyframe(stack_root: Path, *, subs: int, integration_s: float, image: Image.Image | None = None,
                     force: bool = False) -> dict | None:
    """Write one JPEG snapshot when ``subs`` is on the cadence (or ``force``)."""
    stack_root = Path(stack_root)
    index = load_index(stack_root)
    captured = [row["subs"] for row in index["keyframes"]]
    if not force and not should_capture_keyframe(subs, captured):
        return None
    preview = image if image is not None else _open_preview(stack_root)
    if preview is None:
        return None
    filename = f"{int(subs):04d}.jpg"
    dest = keyframes_dir(stack_root) / filename
    _save_keyframe_jpeg(preview, dest)
    row = {"subs": int(subs), "integration_s": float(integration_s or 0), "file": filename, "at": _now()}
    frames = [item for item in index["keyframes"] if item["subs"] != int(subs)]
    frames.append(row)
    frames.sort(key=lambda item: item["subs"])
    index = _prune_keyframes(stack_root, {"keyframes": frames})
    _write_json_atomic(index_path(stack_root), index)
    return row


def maybe_capture_keyframe(session) -> None:
    """Best-effort snapshot after a live preview publish. Never raises."""
    try:
        subs, integration = _stack_counts(session)
        if subs <= 0:
            return
        capture_keyframe(session.root, subs=subs, integration_s=integration)
    except Exception:
        _log.exception("night emergence keyframe capture failed")


def ensure_final_keyframe(stack_root: Path, session=None) -> dict:
    """Make sure the latest stack preview is stored as the last keyframe."""
    stack_root = Path(stack_root)
    if session is not None:
        subs, integration = _stack_counts(session)
    else:
        manifest = _read_json(stack_root / "manifest.json")
        accepted = [rec for rec in (manifest.get("subs") or {}).values() if rec.get("status") == "accepted"]
        subs = len(accepted)
        integration = 0.0
        for rec in accepted:
            try:
                integration += float(((rec.get("header") or {}).get("exptime")) or 0)
            except (TypeError, ValueError):
                pass
    if subs > 0:
        capture_keyframe(stack_root, subs=subs, integration_s=integration, force=True)
    return load_index(stack_root)


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    names = ("Inter-Bold.ttf", "Inter-SemiBold.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf", "LiberationSans-Bold.ttf")
    for folder in _FONT_CANDIDATES:
        for name in names:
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


def _fit_cover(image: Image.Image, width: int, height: int) -> Image.Image:
    src = image.convert("RGB")
    scale = max(width / src.width, height / src.height)
    resized = src.resize((max(1, int(src.width * scale)), max(1, int(src.height * scale))), Image.LANCZOS)
    left = max(0, (resized.width - width) // 2)
    top = max(0, (resized.height - height) // 2)
    return resized.crop((left, top, left + width, top + height))


def render_hud_frame(image: Image.Image, *, target: str, subs: int, integration_s: float,
                     width: int, height: int) -> Image.Image:
    """Compose one emergence frame with the target title and live counters."""
    canvas = Image.new("RGB", (width, height), _BG)
    fitted = _fit_cover(image, width, height)
    canvas.paste(fitted, (0, 0))
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    title_font = _font(max(22, width // 42))
    hud_font = _font(max(16, width // 64))
    pad = max(18, width // 64)
    title = (target or "Star Party").strip() or "Star Party"
    draw.rectangle((0, 0, width, pad * 3 + 8), fill=_HUD_BG)
    draw.text((pad, pad), title, font=title_font, fill=_INK)
    label = f"Sub {int(subs)}   ·   {format_integration(integration_s)} integration"
    bar_h = pad * 2 + 18
    draw.rectangle((0, height - bar_h, width, height), fill=_HUD_BG)
    draw.text((pad, height - bar_h + pad // 2), label, font=hud_font, fill=_ACCENT)
    return Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")


def render_credit_card(*, target: str, credits: list[dict], width: int, height: int,
                       subs: int = 0, integration_s: float = 0) -> Image.Image:
    """Ending card: contributor handles, rig names, and frame counts."""
    canvas = Image.new("RGB", (width, height), _BG)
    draw = ImageDraw.Draw(canvas)
    title_font = _font(max(28, width // 32))
    body_font = _font(max(18, width // 56))
    small_font = _font(max(14, width // 72))
    pad = max(36, width // 28)
    draw.rectangle((0, 0, width, 10), fill=_ACCENT)
    draw.text((pad, pad), "NIGHT EMERGENCE", font=small_font, fill=_ACCENT)
    draw.text((pad, pad + 36), (target or "Star Party").strip() or "Star Party", font=title_font, fill=_INK)
    summary = f"{int(subs)} subs  ·  {format_integration(integration_s)} integration"
    title_h = int(getattr(title_font, "size", 32) or 32)
    body_h = int(getattr(body_font, "size", 18) or 18)
    small_h = int(getattr(small_font, "size", 14) or 14)
    draw.text((pad, pad + 36 + title_h + 16), summary, font=body_font, fill=_MUTED)
    y = pad + 36 + title_h + 64
    draw.text((pad, y), "Contributor rigs", font=body_font, fill=_ACCENT)
    y += body_h + 18
    rows = list(credits or [])
    if not rows:
        draw.text((pad, y), "No contributor credits yet.", font=body_font, fill=_MUTED)
    for row in rows[:12]:
        handle = str(row.get("username") or row.get("handle") or "Member")
        rig = str(row.get("rig") or "Rig").strip() or "Rig"
        frames = int(row.get("frames") or 0)
        line = f"{handle}   ·   {rig}   ·   {frames} frame{'s' if frames != 1 else ''}"
        draw.rectangle((pad - 8, y - 6, width - pad, y + body_h + 10), fill=_PANEL)
        draw.text((pad, y), line, font=body_font, fill=_INK)
        y += body_h + 22
        if y > height - pad * 2:
            break
    leftover = max(0, len(rows) - 12)
    if leftover:
        draw.text((pad, min(y, height - pad)), f"+{leftover} more", font=small_font, fill=_MUTED)
    footer = "Star Party  ·  stacked together"
    draw.text((pad, height - pad - small_h), footer, font=small_font, fill=_MUTED)
    return canvas


def credits_from_manifest(manifest: dict, names: dict[str, str] | None = None) -> list[dict]:
    names = names or {}
    members = manifest.get("members") or {}
    stats: dict[str, dict] = {}
    for rec in (manifest.get("subs") or {}).values():
        if rec.get("status") != "accepted":
            continue
        mid = str(rec.get("member") or "")
        row = stats.setdefault(mid, {"frames": 0, "seconds": 0.0, "rig": None})
        row["frames"] += 1
        try:
            row["seconds"] += float(((rec.get("header") or {}).get("exptime")) or 0)
        except (TypeError, ValueError):
            pass
        profile = rec.get("rig_profile") if isinstance(rec.get("rig_profile"), dict) else None
        rig_name = ""
        if profile:
            rig_name = str(profile.get("name") or "").strip()
        if not rig_name:
            rig_name = str(rec.get("rig") or "").strip()
        if rig_name:
            row["rig"] = rig_name
    credits = []
    for mid, tally in stats.items():
        member = members.get(mid) or {}
        handle = names.get(mid) or member.get("name") or mid or "Member"
        credits.append({
            "username": str(handle),
            "rig": tally.get("rig") or "Rig",
            "frames": int(tally["frames"]),
            "integration_s": float(tally["seconds"]),
        })
    credits.sort(key=lambda row: (-row["frames"], row["username"].lower()))
    return credits


def _load_keyframes(stack_root: Path) -> list[dict]:
    index = load_index(stack_root)
    folder = keyframes_dir(stack_root)
    loaded = []
    for row in index["keyframes"]:
        path = folder / row["file"]
        try:
            with Image.open(path) as im:
                loaded.append({**row, "image": im.convert("RGB")})
        except Exception:
            continue
    if loaded:
        return loaded
    preview = _open_preview(stack_root)
    if preview is None:
        return []
    manifest = _read_json(Path(stack_root) / "manifest.json")
    accepted = [rec for rec in (manifest.get("subs") or {}).values() if rec.get("status") == "accepted"]
    integration = 0.0
    for rec in accepted:
        try:
            integration += float(((rec.get("header") or {}).get("exptime")) or 0)
        except (TypeError, ValueError):
            pass
    return [{"subs": max(1, len(accepted)), "integration_s": integration, "file": "preview", "image": preview}]


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _emergence_frames(keyframes: list[dict], *, target: str, width: int, height: int,
                      fps: int, duration_s: float) -> list[Image.Image]:
    credit_frames = max(1, int(round(min(CREDIT_HOLD_S, duration_s * 0.25) * fps)))
    motion_frames = max(1, int(round(duration_s * fps)) - credit_frames)
    plates = [_fit_cover(row["image"], width, height) for row in keyframes]
    if len(plates) == 1:
        # Fade in from black so a one- or two-sub night still feels like an emergence.
        start = Image.new("RGB", (width, height), _BG)
        only = keyframes[0]
        frames = []
        for i in range(motion_frames):
            t = i / max(1, motion_frames - 1)
            blended = Image.blend(start, plates[0], t)
            hud_subs = max(1, int(round(_lerp(1, only["subs"], t))))
            hud_int = _lerp(0, only["integration_s"], t)
            frames.append(render_hud_frame(blended, target=target, subs=hud_subs,
                                           integration_s=hud_int, width=width, height=height))
        return frames
    frames = []
    spans = len(plates) - 1
    for i in range(motion_frames):
        pos = (i / max(1, motion_frames - 1)) * spans
        left = min(spans - 1, int(pos))
        t = pos - left
        a = keyframes[left]
        b = keyframes[left + 1]
        blended = Image.blend(plates[left], plates[left + 1], t)
        hud_subs = int(round(_lerp(a["subs"], b["subs"], t)))
        hud_int = _lerp(a["integration_s"], b["integration_s"], t)
        frames.append(render_hud_frame(blended, target=target, subs=max(1, hud_subs),
                                       integration_s=hud_int, width=width, height=height))
    return frames


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def _write_frame_sequence(frames: list[Image.Image], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for i, frame in enumerate(frames, start=1):
        frame.save(folder / f"frame_{i:04d}.jpg", "JPEG", quality=88)


def _encode_ffmpeg(frame_dir: Path, dest: Path, fps: int) -> bool:
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-framerate", str(fps),
        "-i", str(frame_dir / "frame_%04d.jpg"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(dest),
    ]
    try:
        proc = subprocess.run(cmd, check=False, capture_output=True, timeout=180)
        return proc.returncode == 0 and dest.is_file() and dest.stat().st_size > 32
    except Exception:
        _log.exception("ffmpeg night emergence encode failed")
        return False


def _encode_webp(frames: list[Image.Image], dest: Path, fps: int) -> bool:
    try:
        duration = max(1, int(round(1000 / fps)))
        frames[0].save(dest, "WEBP", save_all=True, append_images=frames[1:], duration=duration, loop=0, quality=80)
        return dest.is_file() and dest.stat().st_size > 32
    except Exception:
        _log.exception("animated webp fallback failed")
        return False


def _encode_gif(frames: list[Image.Image], dest: Path, fps: int) -> bool:
    try:
        duration = max(1, int(round(1000 / fps)))
        paletted = [frame.convert("P", palette=Image.ADAPTIVE) for frame in frames]
        paletted[0].save(dest, "GIF", save_all=True, append_images=paletted[1:], duration=duration, loop=0)
        return dest.is_file() and dest.stat().st_size > 32
    except Exception:
        _log.exception("gif fallback failed")
        return False


def _encode_zip(frame_dir: Path, dest: Path) -> bool:
    try:
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(frame_dir.glob("frame_*.jpg")):
                zf.write(path, path.name)
        return dest.is_file() and dest.stat().st_size > 32
    except Exception:
        _log.exception("frame bundle fallback failed")
        return False


def _media_for(path: Path) -> tuple[str, str]:
    suffix = path.suffix.lower()
    if suffix == ".mp4":
        return "video/mp4", "mp4"
    if suffix == ".webm":
        return "video/webm", "webm"
    if suffix == ".webp":
        return "image/webp", "webp"
    if suffix == ".gif":
        return "image/gif", "gif"
    return "application/zip", "zip"


def current_status(stack_root: Path) -> dict:
    stack_root = Path(stack_root)
    stored = _read_json(status_path(stack_root))
    job = None
    with _jobs_guard:
        job = dict(_jobs.get(str(stack_root)) or {})
    state = job.get("state") or stored.get("state") or "idle"
    output = stored.get("file")
    ready = bool(output) and (timelapse_dir(stack_root) / output).is_file() and state == "ready"
    media_type, fmt = (None, None)
    if ready:
        media_type, fmt = _media_for(Path(output))
    return {
        "state": "ready" if ready else state,
        "progress": float(job.get("progress") if job else stored.get("progress") or (1.0 if ready else 0.0)),
        "ready": ready,
        "format": fmt or stored.get("format"),
        "media_type": media_type or stored.get("media_type"),
        "filename": stored.get("filename"),
        "duration_s": stored.get("duration_s") or render_settings()["duration_s"],
        "keyframes": len(load_index(stack_root).get("keyframes") or []),
        "error": job.get("error") or stored.get("error"),
        "ffmpeg": ffmpeg_available(),
    }


def output_file(stack_root: Path) -> Path | None:
    stored = _read_json(status_path(stack_root))
    name = stored.get("file")
    if not name:
        return None
    path = timelapse_dir(stack_root) / str(name)
    return path if path.is_file() else None


def render_timelapse(stack_root: Path, *, target: str, credits: list[dict] | None = None,
                     session=None) -> dict:
    """Render the shareable clip. Always writes a downloadable file or records an error."""
    stack_root = Path(stack_root)
    settings = render_settings()
    width, height, fps = settings["width"], settings["height"], settings["fps"]
    duration_s = settings["duration_s"]
    key = str(stack_root)
    tmp_root = Path(tempfile.mkdtemp(prefix="night-emergence-", dir=str(timelapse_dir(stack_root))))
    try:
        _set_job(key, state="running", progress=0.05, error=None)
        ensure_final_keyframe(stack_root, session=session)
        keyframes = _load_keyframes(stack_root)
        if not keyframes:
            raise RuntimeError("No stack preview is available yet.")
        last = keyframes[-1]
        motion = _emergence_frames(keyframes, target=target, width=width, height=height, fps=fps, duration_s=duration_s)
        _set_job(key, state="running", progress=0.55)
        credit = render_credit_card(target=target, credits=credits or [], width=width, height=height,
                                    subs=last["subs"], integration_s=last["integration_s"])
        hold = max(1, int(round(duration_s * fps)) - len(motion))
        frames = motion + [credit] * hold
        frame_dir = tmp_root / "frames"
        _write_frame_sequence(frames, frame_dir)
        _set_job(key, state="running", progress=0.75)

        out_dir = timelapse_dir(stack_root)
        chosen: Path | None = None
        if ffmpeg_available():
            mp4 = tmp_root / "night-emergence.mp4"
            if _encode_ffmpeg(frame_dir, mp4, fps):
                chosen = mp4
        if chosen is None:
            webp = tmp_root / "night-emergence.webp"
            if _encode_webp(frames, webp, fps):
                chosen = webp
        if chosen is None:
            gif = tmp_root / "night-emergence.gif"
            if _encode_gif(frames, gif, fps):
                chosen = gif
        if chosen is None:
            bundle = tmp_root / "night-emergence.zip"
            if _encode_zip(frame_dir, bundle):
                chosen = bundle
        if chosen is None:
            raise RuntimeError("Could not encode the Night Emergence export.")

        media_type, fmt = _media_for(chosen)
        filename = f"night-emergence.{fmt}"
        dest = out_dir / filename
        atomic_replace(chosen, dest)
        # Drop older encodings so download always serves the latest format.
        for stale in out_dir.glob("night-emergence.*"):
            if stale != dest:
                stale.unlink(missing_ok=True)
        payload = {
            "state": "ready",
            "progress": 1.0,
            "file": filename,
            "filename": filename,
            "format": fmt,
            "media_type": media_type,
            "duration_s": duration_s,
            "width": width,
            "height": height,
            "fps": fps,
            "frames": len(frames),
            "keyframes": len(keyframes),
            "ffmpeg": ffmpeg_available(),
            "error": None,
            "at": _now(),
        }
        _write_json_atomic(status_path(stack_root), payload)
        _set_job(key, state="ready", progress=1.0, error=None)
        return current_status(stack_root)
    except Exception as exc:
        _log.exception("night emergence render failed")
        payload = {
            "state": "error",
            "progress": 0.0,
            "error": str(exc) or "Night Emergence export failed.",
            "at": _now(),
        }
        try:
            _write_json_atomic(status_path(stack_root), payload)
        except Exception:
            pass
        _set_job(key, state="error", progress=0.0, error=payload["error"])
        return current_status(stack_root)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def _set_job(key: str, **fields) -> None:
    with _jobs_guard:
        row = dict(_jobs.get(key) or {})
        row.update(fields)
        _jobs[key] = row


def start_render(stack_root: Path, *, target: str, credits: list[dict] | None = None, session=None,
                 wait: bool = False) -> dict:
    stack_root = Path(stack_root)
    key = str(stack_root)
    with _jobs_guard:
        current = _jobs.get(key) or {}
        if current.get("state") == "running":
            already = True
        else:
            already = False
            _jobs[key] = {"state": "running", "progress": 0.01, "error": None}
    if already:
        return current_status(stack_root)
    if wait or os.environ.get("TIMELAPSE_SYNC") == "1":
        return render_timelapse(stack_root, target=target, credits=credits, session=session)

    def _run():
        render_timelapse(stack_root, target=target, credits=credits, session=session)

    thread = threading.Thread(target=_run, name=f"night-emergence-{stack_root.name}", daemon=True)
    thread.start()
    return current_status(stack_root)


def wait_until_ready(stack_root: Path, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = current_status(stack_root)
        if status["state"] in {"ready", "error"}:
            return status
        time.sleep(0.05)
    return current_status(stack_root)
