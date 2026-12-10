"""Browse the Phase 3 connection for calibration frames using read-only share operations."""
from datetime import datetime, timezone

from .names import CALIBRATION_ROOTS, calibration_kind_of, parse_asiair_name
from .share import RemoteFile


def roots_for(kind):
    if kind not in {"flat", "dark", "bias", "darkflat"}:
        raise ValueError("Choose a calibration frame type.")
    return [root for root in CALIBRATION_ROOTS if calibration_kind_of(root + "/frame.fit") == kind]


def listed_entry(share, path):
    """Require each path component to be a plain entry in its parent listing."""
    from app.manual_calibration import relative_parts

    parent = ""
    parts = relative_parts(path)
    for index, part in enumerate(parts):
        try:
            entry = next((e for e in share.scandir(parent) if e.name == part and not e.is_link), None)
        except FileNotFoundError:
            entry = None
        if entry is None or (index < len(parts) - 1 and not entry.is_dir):
            raise FileNotFoundError(path)
        parent = f"{parent}/{part}" if parent else part
    return entry


def walk_calibration(share, root):
    from app.manual_calibration import relative_parts, require_under

    pending = [(root, 0)]
    while pending:
        folder, depth = pending.pop()
        try:
            entries = share.scandir(folder)
        except FileNotFoundError:
            continue
        for entry in entries:
            path = f"{folder}/{entry.name}"
            try:
                if len(relative_parts(entry.name)) != 1:
                    continue
                require_under(path, root)
            except ValueError:
                continue
            if entry.is_link:
                continue
            if entry.is_dir:
                if depth < 4:
                    pending.append((path, depth + 1))
            else:
                yield RemoteFile(path, entry.name, entry.size, entry.mtime_ns)


def _cards(share, path):
    from astropy.io import fits

    try:
        with share.open_rb(path) as stream:
            data = bytearray()
            for _ in range(6):
                start = len(data)
                block = stream.read(2880)
                if len(block) != 2880:
                    break
                data.extend(block)
                if any(data[i:i + 8] == b"END     " for i in range(start, len(data), 80)):
                    return fits.Header.fromstring(data.decode("ascii"))
    except (OSError, ValueError):
        pass
    return {}


def list_frames(share, kind):
    from app.manual_calibration import MAX_FILE, require_under

    rows = []
    for root in roots_for(kind):
        try:
            if not listed_entry(share, root).is_dir:
                continue
        except FileNotFoundError:
            continue
        for item in walk_calibration(share, root):
            if calibration_kind_of(item.path) != kind or not 0 < item.size <= MAX_FILE:
                continue
            try:
                name = require_under(item.path, root)
            except ValueError:
                continue
            try:
                meta = parse_asiair_name(name)
            except ValueError:
                meta = parse_asiair_name("")
            header = _cards(share, item.path)
            captured = header.get("DATE-OBS") or datetime.fromtimestamp(
                meta.captured_at or item.mtime_ns / 1e9, timezone.utc).isoformat()
            rows.append({
                "root": root, "path": item.path, "name": name, "size": item.size,
                "filter": header.get("FILTER", meta.filter),
                "exposure": header.get("EXPTIME", header.get("EXPOSURE", meta.exptime)),
                "date": str(captured),
            })
    return sorted(rows, key=lambda row: row["path"])


def frame_reader(share, kind, root, path):
    from app.manual_calibration import MAX_FILE, require_under

    if root not in roots_for(kind):
        raise ValueError("Choose a listed ASIAIR calibration folder.")
    require_under(path, root)
    if calibration_kind_of(path) != kind or len(path.split("/")) > 7:
        raise ValueError("Choose a calibration frame inside the selected folder.")
    entry = listed_entry(share, path)
    if entry.is_dir or not 0 < entry.size <= MAX_FILE:
        raise ValueError("Choose a calibration file of up to 128 MiB.")
    # Open before starting the response so network failures surface as HTTP errors.
    return share.open_rb(path), entry.size
