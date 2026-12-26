"""Offline CPU rebuild of a stack session from its retained raw lights."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales

from ..manual_calibration import root_for_profile
from .background import subtract_spatial_background
from .calibration import CalibrationError, cosmetic_correct
from .channels import CHANNELS, COLOR, OTHER, PLANE, classify_sub
from .debayer import BAND_ROWS, debayer
from .fitsio import load_fits
from .outputs import fsync_dir, publish_tmp, write_master_fits
from .party_accumulator import PartyAccumulator
from .party_wcs import _celestial_wcs, build_party_wcs, solve_field
from .quality_weights import FrameMetrics, measure_frame, quality_weight
from .reprojection import reproject_frame
from .session import LiveParams, SessionError, StackSession, _file_lock
from .split_masters import _osc_filter

# Increment when changes to the pipeline invalidate existing checkpoints.
_PIPELINE_VERSION = 1
_LAYER_SCALE_RATIO = 1.5


@dataclass(frozen=True)
class PreparedSub:
    cache: Path
    member: str
    header: fits.Header
    metrics: FrameMetrics
    channel: str
    filter_name: str
    exptime: float
    scale: float


def _fingerprint(path: Path) -> tuple:
    stat = path.stat()
    return str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _snapshot(session: StackSession, ids: list[str], solve_config: Path | None) -> str:
    manifest = session.m
    files = []
    missing = []
    members = set()
    manual_inputs = set()
    for sid in ids:
        rec = manifest["subs"][sid]
        members.add(session._path_id(rec["member"], "member"))
        path = session._raw_path(session._path_id(sid, "sub"))
        library = root_for_profile(rec["member"], rec.get("rig_profile"))
        if library is not None:
            manual = set(library.glob("*.fits"))
            manual_inputs.update(manual)
        try:
            files.append(_fingerprint(path))
        except FileNotFoundError:
            missing.append(sid)
    if missing:
        raise ValueError(f"Missing retained raw FITS for {len(missing)} accepted sub(s): {', '.join(missing[:10])}")

    files.extend(_fingerprint(p) for p in sorted(manual_inputs))

    # Include library candidates because calibration can select another stack's offset frame.
    for member in sorted(members):
        for folder in sorted(session.root.parent.glob(f"*/calib/{member}/*")):
            files.extend(_fingerprint(p) for p in sorted(folder.glob("master_*.fits")))
            provenance = folder / "provenance.json"
            if provenance.is_file():
                files.append(_fingerprint(provenance))
            # Legacy masters can derive matching metadata from their first raw.
            for kind in ("bias", "darkflat"):
                first = min((folder / "raw" / kind).glob("*.fits"), default=None)
                if first is not None:
                    files.append(_fingerprint(first))
    if solve_config is not None:
        files.append(_fingerprint(solve_config))
    settings = {key: manifest.get(key) for key in ("id", "name", "live", "calibration", "autocal", "reference")}
    records = [(sid, manifest["subs"][sid]["member"], manifest["subs"][sid].get("rig")) for sid in ids]
    encoded = json.dumps([_PIPELINE_VERSION, settings, records, files], sort_keys=True)
    return hashlib.sha256(encoded.encode()).hexdigest()[:24]


def _prepare(session: StackSession, sid: str, cache: Path, solve_config: Path | None) -> PreparedSub:
    rec = session.m["subs"][sid]
    member, rig = rec["member"], rec.get("rig") or "default"
    if not cache.is_file():
        path = session._raw_path(sid)
        image, header, info = load_fits(path)
        wcs = _celestial_wcs(header) or solve_field(path, config=solve_config)
        if wcs is None:
            raise ValueError(f"Sub {sid} has no celestial WCS and local plate solving failed")
        if image.ndim != 2 and (image.ndim != 3 or image.shape[-1] != 3):
            raise ValueError(f"Sub {sid} must be mono, Bayer, or RGB")
        if image.ndim == 2:
            cal, *_ = session._calibration_for_light(member, rig, path, rec.get("rig_profile"), header=header)
            image = cal.apply(image, info.exptime, bayer=bool(info.bayerpat), inplace=True)
            if not cal.manual and LiveParams.from_dict(session.m.get("live")).cosmetic:
                image, _ = cosmetic_correct(image, cfa=bool(info.bayerpat), inplace=True)
            if info.bayerpat:
                image = debayer(image, info.bayerpat, band_rows=BAND_ROWS)

        image = subtract_spatial_background(image)[0]
        metrics = measure_frame(image)
        channel = classify_sub(info.filter_name, is_cfa=False, is_rgb=image.ndim == 3)
        if channel == COLOR:
            filter_name = _osc_filter(info.filter_name)
        else:
            filter_name = (info.filter_name or OTHER).strip().casefold() if channel == OTHER else channel
        grid_header = wcs.to_header(relax=True)
        grid_header["NAXIS1"], grid_header["NAXIS2"] = image.shape[1], image.shape[0]
        scale = float(min(proj_plane_pixel_scales(wcs)))
        metadata = json.dumps({
            "header": grid_header.tostring(), "metrics": asdict(metrics), "exptime": info.exptime,
            "channel": channel, "filter_name": filter_name, "scale": scale,
        })
        with NamedTemporaryFile(dir=cache.parent, prefix=".sub-", suffix=".tmp", delete=False) as handle:
            tmp = Path(handle.name)
        try:
            with tmp.open("wb") as handle:
                np.savez(handle, image=image, metadata=metadata)
            publish_tmp(tmp, cache)
        finally:
            tmp.unlink(missing_ok=True)

    with np.load(cache, allow_pickle=False) as stored:
        metadata = json.loads(stored["metadata"].item())
    metadata["header"] = fits.Header.fromstring(metadata["header"])
    metadata["metrics"] = FrameMetrics(**metadata["metrics"])
    return PreparedSub(cache, member, **metadata)


def _filter_keys(sub: PreparedSub) -> list[tuple[str, str]]:
    if sub.channel == COLOR:
        keys = [(COLOR, sub.filter_name)]
        if sub.filter_name == "L":
            keys.extend(("mono", plane) for plane in PLANE)
        return keys
    return [("other" if sub.channel == OTHER else "mono", sub.filter_name)]


def _filename(key: tuple[str, str]) -> str:
    kind, name = key
    if kind == "mono":
        return f"{name}.fits"
    # IDs derived from user-supplied optical filters must be portable path components.
    segment = quote(name, safe="")
    if len(segment) > 120:
        segment = hashlib.sha256(name.encode()).hexdigest()
    return f"{kind}-{segment}.fits"


def _write_layer(
    folder: Path, subs: list[PreparedSub], session: StackSession, layer: str,
    reference: PreparedSub | None, signature: str,
) -> None:
    grid, shape = build_party_wcs((sub.header for sub in subs), coarsest=layer == "wide")
    accumulator = PartyAccumulator(shape)
    groups: dict[tuple[str, str], list[PreparedSub]] = {}
    references = {}
    for sub in subs:
        references.setdefault((sub.channel, sub.filter_name), sub)
    if reference is not None and reference in subs:
        references[reference.channel, reference.filter_name] = reference

    for sub in subs:
        source_wcs = WCS(sub.header).celestial
        ref = references[sub.channel, sub.filter_name]
        # Compare star widths in angular units across differently sampled rigs.
        metrics = _angular_metrics(sub)
        weight = quality_weight(metrics, _angular_metrics(ref))
        with np.load(sub.cache, allow_pickle=False) as stored:
            image = stored["image"]
        planes = [image] if image.ndim == 2 else np.moveaxis(image, -1, 0)
        keys = _filter_keys(sub)
        for key in keys:
            groups.setdefault(key, []).append(sub)
        for index, plane in enumerate(planes):
            flux, weights, footprint = reproject_frame(plane, source_wcs, grid, shape)
            # Convert integrated overlap to full-pixel units before weighting by coverage.
            np.divide(flux, footprint, out=flux, where=footprint > 0)
            if sub.channel == COLOR:
                accumulator.add(sub.member, (*keys[0], index), flux, weights * weight)
                if len(keys) > 1:
                    accumulator.add(sub.member, keys[index + 1], flux, weights * weight)
            else:
                accumulator.add(sub.member, keys[0], flux, weights * weight)

    folder.mkdir(parents=True, exist_ok=True)
    wcs_header = grid.to_header()
    # Match the live master convention of favoring color and then named filters.
    order = {channel: index for index, channel in enumerate((*CHANNELS, OTHER))}

    def priority(key):
        kind, name = key
        channel = name if kind == "mono" else kind
        return order[channel], -len(groups[key]), key

    primary = min(groups, key=priority)
    for key, contributors in groups.items():
        kind, name = key
        image = (np.stack([accumulator.master((*key, i)) for i in range(3)], axis=-1)
                 if kind == COLOR else accumulator.master(key))
        meta = {
            "object": session.m["name"], "session": session.m["id"], "ncombine": len(contributors),
            "filter": name, "exptime": sum(s.exptime for s in contributors),
            "extra": {"LAYER": layer, "FINREPR": _PIPELINE_VERSION, "REPROCID": signature},
            "unit_comment": "linear ADU per output pixel",
            "history": [
                "Final reprocess from retained raw lights.",
                "Available session calibration applied to mono and CFA lights.",
                "CFA debayered before fitting a per-plane quadratic background.",
                "Reference-relative noise, FWHM, roundness and transparency weights.",
                "Flux-conserving reprojection to party WCS, weighted by pixel coverage.",
                "Party accumulator weighted mean. Linear data without stretch.",
            ],
        }
        write_master_fits(folder / _filename(key), image, meta=meta, wcs_header=wcs_header)
        if key == primary:
            write_master_fits(folder / "master.fits", image, meta=meta, wcs_header=wcs_header)
    fsync_dir(folder)


def _angular_metrics(sub: PreparedSub) -> FrameMetrics:
    fwhm = sub.metrics.fwhm_px
    return replace(sub.metrics, fwhm_px=None if fwhm is None else fwhm * sub.scale * 3600)


def final_reprocess(root: str | Path, *, solve_config: Path | None = None, progress=None) -> Path:
    """Publish and return the FITS directory for the current accepted raw inputs."""
    def note(message: str) -> None:
        if progress is not None:
            progress(message)

    root = Path(root).resolve()
    if not (root / "manifest.json").is_file():
        raise SessionError(f"no stack session at {root}", 404)
    solve_config = Path(solve_config).resolve() if solve_config is not None else None
    with _file_lock(root / ".lock"):
        session = StackSession(root)
        session._refuse_if_cleared()
        ids = session.accepted_ids()
        if not ids:
            raise ValueError("No accepted party subs to reprocess")
        note("Checking retained raw lights")
        signature = _snapshot(session, ids, solve_config)
        output = root / "final_reprocess"
        destination = output / signature
        staging = output / f".{signature}.partial"
        cache = staging / "subs"
        products = staging / "products"
        for folder in (output, destination, staging, cache, products):
            if folder.is_symlink():
                raise ValueError(f"Reprocess directory cannot be a symbolic link: {folder}")
        if destination.is_dir():
            note("Final masters already match the current inputs")
            return destination
        cache.mkdir(parents=True, exist_ok=True)
        note(f"Preparing {len(ids)} accepted lights")
        prepared = [_prepare(session, sid, cache / f"{sid}.npz", solve_config) for sid in ids]
        reference_id = (session.m.get("reference") or {}).get("sub")
        reference = next((sub for sid, sub in zip(ids, prepared) if sid == reference_id), None)
        layers = {"party": prepared}
        finest = min(sub.scale for sub in prepared)
        if max(sub.scale for sub in prepared) >= finest * _LAYER_SCALE_RATIO:
            layers["wide"] = prepared
            layers["detail"] = [sub for sub in prepared if sub.scale < finest * _LAYER_SCALE_RATIO]
        products.mkdir(exist_ok=True)
        for layer, subs in layers.items():
            finished = products / layer
            working = staging / layer
            if finished.is_symlink() or working.is_symlink():
                raise ValueError(f"Reprocess layer directory cannot be a symbolic link: {layer}")
            if finished.is_dir():
                continue
            # An interrupted layer can contain partial exports or abandoned temp files.
            if working.is_dir():
                shutil.rmtree(working)
            note(f"Building {layer} master")
            _write_layer(working, subs, session, layer, reference, signature)
            working.rename(finished)
            fsync_dir(products)
        if _snapshot(session, ids, solve_config) != signature:
            raise ValueError("Reprocess inputs changed during the rebuild. Run again with the current inputs.")
        products.rename(destination)
        fsync_dir(output)
        shutil.rmtree(staging)
        note("Final FITS masters published")
        return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path, help="Stack directory containing manifest.json and raw/")
    parser.add_argument("--solve-config", type=Path, help="Optional local astrometry.net configuration")
    args = parser.parse_args()
    try:
        print(final_reprocess(args.session, solve_config=args.solve_config))
    except (CalibrationError, OSError, SessionError, ValueError) as exc:
        parser.exit(1, f"Final reprocess failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
