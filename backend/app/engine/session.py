"""Live, multi-member party stack with contribution tracking and leave policy.

State lives in one directory::

    <root>/manifest.json        members, subs, settings, history
    <root>/calib/<member>/<rig>/ master bias/dark/flat FITS
    <root>/cache/<sub>.npy       registered + normalized frame (float32 HxWx3)
    <root>/outputs/              master.fits (linear) + stretched TIFF/PNG/JPEG

Leave policy (Justin, Nov 14 2026): when a member leaves, their subs STAY in
the shared stack by default and they keep their credit. A member may opt to
pull their subs out when leaving; those subs are marked ``withdrawn``, their
cached registered pixels are deleted, and the master is re-integrated from
everyone else's data.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import shutil
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from astropy.io import fits
from scipy.spatial import cKDTree

from .align import AlignmentError, Transform, find_transform, phase_correlate, warp
from .calibration import CalibrationError, CalibrationSet, cosmetic_correct, save_master
from .debayer import debayer
from .fitsio import load_fits
from .integrate import IntegrationParams, RunningStack, compute_normalization, integrate, robust_stats
from .outputs import write_jpeg, write_master_fits, write_png16, write_preview_png, write_tiff16
from .stars import assess, detect_stars, luminance
from .stretch import StretchParams, apply_stretch, channel_balance

ACTIVE = "active"
LEFT = "left"
KEEP = "kept"
WITHDRAWN = "withdrawn"


class SessionError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class LiveParams:
    full_restack_limit: int = 40  # full rejection integration after every sub up to this many
    full_restack_every: int = 10  # beyond the limit, full integration every N subs; running mean between
    bin_factor: int = 1  # software binning after debayer (2 = quarter the pixels)
    cosmetic: bool = True  # remove isolated hot/cold pixels before debayering
    phase_fallback: bool = True  # few-star subs from the reference's rig: align by phase correlation
    write_outputs: bool = True

    @classmethod
    def from_dict(cls, d: dict | None) -> "LiveParams":
        base = cls()
        for k, v in (d or {}).items():
            if hasattr(base, k):
                setattr(base, k, type(getattr(base, k))(v))
        return base


def _bin(rgb: np.ndarray, f: int) -> np.ndarray:
    if f <= 1:
        return rgb
    h, w = rgb.shape[:2]
    h2, w2 = h - h % f, w - w % f
    v = rgb[:h2, :w2].reshape(h2 // f, f, w2 // f, f, rgb.shape[2])
    return np.nanmean(v, axis=(1, 3)).astype(np.float32)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class StackSession:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        if not (self.root / "manifest.json").exists():
            raise SessionError(f"no stack session at {self.root}", 404)
        self.m = json.loads((self.root / "manifest.json").read_text())
        self._running: RunningStack | None = None

    # ------------------------------------------------------------ lifecycle
    @classmethod
    def create(cls, root, name: str = "Star Party stack", session_id: str | None = None,
               integration: dict | None = None, stretch: dict | None = None, live: dict | None = None,
               party_id: int | None = None) -> "StackSession":
        root = Path(root)
        if (root / "manifest.json").exists():
            raise SessionError("session already exists", 409)
        for sub in ("cache", "calib", "outputs"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        manifest = {
            "schema": 1,
            "id": session_id or uuid.uuid4().hex[:12],
            "name": name,
            "party_id": party_id,
            "created_at": _now(),
            "version": 0,
            "members": {},
            "subs": {},
            "reference": None,
            "integration": IntegrationParams.from_dict(integration).to_dict(),
            "stretch": StretchParams.from_dict(stretch).to_dict(),
            "live": asdict(LiveParams.from_dict(live)),
            "calibration": {},
            "last_integration": None,
            "events": [],
        }
        (root / "manifest.json").write_text(json.dumps(manifest, indent=2))
        return cls(root)

    @contextmanager
    def _locked(self):
        lock = open(self.root / ".lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.m = json.loads((self.root / "manifest.json").read_text())
            yield
            self._save()
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    def _save(self) -> None:
        tmp = self.root / "manifest.json.tmp"
        tmp.write_text(json.dumps(self.m, indent=2, default=float))
        tmp.replace(self.root / "manifest.json")

    def _event(self, kind: str, **data) -> None:
        self.m["events"].append({"at": _now(), "kind": kind, **data})
        self.m["events"] = self.m["events"][-500:]

    # ------------------------------------------------------------ members
    def join(self, member_id: str, display_name: str | None = None, host: bool = False) -> dict:
        member_id = str(member_id)
        with self._locked():
            mem = self.m["members"].get(member_id)
            if mem is None:
                mem = {
                    "id": member_id,
                    "name": display_name or member_id,
                    "host": bool(host),
                    "status": ACTIVE,
                    "joined_at": _now(),
                    "left_at": None,
                    "subs_on_leave": None,
                }
                self.m["members"][member_id] = mem
                self._event("join", member=member_id)
            else:
                mem["status"] = ACTIVE
                mem["left_at"] = None
                if display_name:
                    mem["name"] = display_name
                self._event("rejoin", member=member_id)
            return dict(mem)

    def leave(self, member_id: str, remove_subs: bool = False) -> dict:
        """Member leaves. Default: their subs stay in the stack. Opt-out pulls them out."""
        member_id = str(member_id)
        with self._locked():
            mem = self.m["members"].get(member_id)
            if mem is None:
                raise SessionError("not a member of this stack", 404)
            mem["status"] = LEFT
            mem["left_at"] = _now()
            mem["subs_on_leave"] = WITHDRAWN if remove_subs else KEEP
            removed = []
            if remove_subs:
                for sid, sub in self.m["subs"].items():
                    if sub["member"] == member_id and sub["status"] == "accepted":
                        sub["status"] = WITHDRAWN
                        sub["withdrawn_at"] = _now()
                        removed.append(sid)
                        cache = self.root / "cache" / f"{sid}.npy"
                        if cache.exists():
                            cache.unlink()
                if self.m["reference"] and self.m["reference"].get("sub") in removed:
                    # Keep the grid geometry (no pixels of theirs remain) but say so.
                    self.m["reference"]["owner_withdrawn"] = True
                    ref_npy = self.root / "reference_stats.npz"
                    if ref_npy.exists():
                        pass  # star positions only; no image data
            self._event("leave", member=member_id, subs=mem["subs_on_leave"], withdrawn=len(removed))
            needs_restack = bool(removed)
        result = {"member": dict(self.m["members"][member_id]), "withdrawn_subs": removed}
        if needs_restack:
            if self.accepted_ids():
                result["integration"] = self.integrate()
            else:
                self._clear_outputs()
                with self._locked():
                    self.m["last_integration"] = None
                    self.m["version"] += 1
        return result

    # ------------------------------------------------------------ calibration
    def set_calibration(self, member_id: str, rig: str = "default", bias=None, darks=None, flats=None,
                        dark_flats=None, bayer: bool = True) -> dict:
        member_id = str(member_id)
        if member_id not in self.m["members"]:
            raise SessionError("join the stack first", 403)
        cal = CalibrationSet.build(bias=bias, darks=darks, flats=flats, dark_flats=dark_flats, bayer=bayer)
        folder = self.root / "calib" / member_id / rig
        folder.mkdir(parents=True, exist_ok=True)
        if cal.bias is not None:
            save_master(folder / "master_bias.fits", cal.bias, "Bias")
        if cal.dark is not None:
            save_master(folder / "master_dark.fits", cal.dark, "Dark", cal.dark_exptime)
        if cal.flat is not None:
            save_master(folder / "master_flat.fits", cal.flat, "Flat")
        with self._locked():
            self.m["calibration"].setdefault(member_id, {})[rig] = {
                **cal.describe(), "dark_exptime": cal.dark_exptime, "bayer": bayer, "updated_at": _now()}
        return self.m["calibration"][member_id][rig]

    def _load_calibration(self, member_id: str, rig: str) -> CalibrationSet:
        info = self.m["calibration"].get(member_id, {}).get(rig)
        cal = CalibrationSet()
        if not info:
            return cal
        folder = self.root / "calib" / member_id / rig
        if (folder / "master_bias.fits").exists():
            cal.bias = fits.getdata(folder / "master_bias.fits").astype(np.float32)
        if (folder / "master_dark.fits").exists():
            cal.dark = fits.getdata(folder / "master_dark.fits").astype(np.float32)
            cal.dark_exptime = float(info.get("dark_exptime", 0))
            from .calibration import hot_pixel_map
            cal.hot_pixels = hot_pixel_map(cal.dark, cal.bias)
        if (folder / "master_flat.fits").exists():
            cal.flat = fits.getdata(folder / "master_flat.fits").astype(np.float32)
        return cal

    # ------------------------------------------------------------ subs
    def accepted_ids(self) -> list[str]:
        return [sid for sid, s in self.m["subs"].items() if s["status"] == "accepted"]

    def add_sub(self, member_id: str, path: str | Path, rig: str = "default", filename: str | None = None,
                integrate_now: bool | None = None) -> dict:
        member_id = str(member_id)
        path = Path(path)
        mem = self.m["members"].get(member_id)
        if mem is None:
            raise SessionError("join the stack first", 403)
        if mem["status"] != ACTIVE:
            raise SessionError("you left this party; rejoin to add subs", 409)
        digest = _sha256(path)
        for sid, s in self.m["subs"].items():
            if s["sha256"] == digest:
                return {**s, "duplicate": True}
        sid = uuid.uuid4().hex[:12]
        rec = {
            "id": sid, "member": member_id, "rig": rig, "filename": filename or path.name, "sha256": digest,
            "received_at": _now(), "status": "failed", "reason": None, "header": None, "quality": None,
            "transform": None, "normalization": None, "weight": 0.0, "rejected_pixel_fraction": None,
            "calibrated": [],
        }
        t0 = time.time()
        try:
            data, _, info = load_fits(path)
            rec["header"] = info.to_dict()
            if info.imagetyp != "light":
                rec["status"], rec["reason"] = "rejected", f"{info.imagetyp} frame, not a light (upload it as calibration)"
                return self._store_sub(rec)
            cal = self._load_calibration(member_id, rig)
            is_cfa = data.ndim == 2 and bool(info.bayerpat)
            if data.ndim == 2 and not cal.empty:
                data = cal.apply(data, info.exptime, bayer=is_cfa)
                rec["calibrated"] = [k for k in ("bias", "dark", "flat") if getattr(cal, k) is not None]
            if data.ndim == 2 and LiveParams.from_dict(self.m["live"]).cosmetic:
                data, fixed = cosmetic_correct(data, cfa=is_cfa)
                rec["cosmetic_pixels"] = fixed
            if is_cfa:
                rgb = debayer(data, info.bayerpat)
            elif data.ndim == 2:
                rgb = np.repeat(data[..., None], 3, axis=2)
                rec["mono"] = True
            else:
                rgb = data.astype(np.float32)
            rgb = _bin(rgb, int(self.m["live"].get("bin_factor", 1)))
            lum = luminance(rgb)
            stars = detect_stars(lum)
            q = assess(stars)
            rec["quality"] = q.to_dict()
            few_stars = q.status != "accepted" and "few_stars" in q.flags
            live = LiveParams.from_dict(self.m["live"])
            if q.status != "accepted" and not (few_stars and live.phase_fallback):
                rec["status"], rec["reason"] = "rejected", q.reason
                return self._store_sub(rec)
            if few_stars:
                rec["flags"] = ["low_stars"]
            ref = self.m["reference"]
            if ref is None:
                transform = Transform.identity()
                transform.inliers = len(stars)
                aligned = rgb
                loc, scale = robust_stats(rgb)
                ref = {
                    "sub": sid, "member": member_id, "shape": list(rgb.shape[:2]),
                    "stars": np.column_stack([stars.x, stars.y, stars.flux]).tolist(),
                    "loc": loc.tolist(), "scale": scale.tolist(), "noise": float(stars.noise),
                    "fwhm": q.fwhm, "set_at": _now(),
                }
                star_ratio = 1.0
                np.save(self.root / "reference_lum.npy", lum)
            else:
                ref_xy = np.asarray(ref["stars"]).reshape(-1, 3)[:, :2]
                transform = None
                why = None
                if len(stars) >= 8 and len(ref_xy) >= 8:
                    try:
                        transform = find_transform(stars.xy(), ref_xy)
                    except AlignmentError as exc:
                        why = str(exc)
                else:
                    why = "too few stars for pattern matching"
                sparse = len(stars) < 8 or len(ref_xy) < 8
                # Phase correlation is only a fallback for star-poor frames; a frame with
                # plenty of stars that does not pattern-match is a different field.
                if transform is None and sparse and live.phase_fallback and list(lum.shape) == list(ref["shape"]):
                    try:
                        transform = phase_correlate(lum, np.load(self.root / "reference_lum.npy"))
                        rec.setdefault("flags", []).append("phase_aligned")
                    except (AlignmentError, OSError) as exc:
                        why = f"{why}; phase correlation: {exc}"
                if transform is None:
                    rec["status"], rec["reason"] = "rejected", f"could not align: {why}"
                    return self._store_sub(rec)
                aligned = warp(rgb, transform, tuple(ref["shape"]))
                covered = float(np.isfinite(aligned[..., 0]).mean())
                rec["overlap"] = round(covered, 3)
                if covered < 0.2:
                    rec["status"], rec["reason"] = "rejected", f"only {covered:.0%} overlap with the shared field"
                    return self._store_sub(rec)
                star_ratio = self._star_ratio(aligned, ref)
            norm = compute_normalization(aligned, ref["loc"], ref["scale"], star_ratio=star_ratio, noise_px=stars.noise)
            # Noise per reference-pixel area (see docs): sigma * k * scale.
            sigma_eq = max(stars.noise * float(np.mean(norm.k)) * transform.scale, 1e-9)
            weight = 1.0 / sigma_eq**2
            params = IntegrationParams.from_dict(self.m["integration"])
            if params.weighting == "equal":
                weight = 1.0
            elif params.weighting == "exposure":
                weight = max(info.exptime, 1e-3)
            normalized = norm.apply(aligned) if params.normalize else aligned
            np.save(self.root / "cache" / f"{sid}.npy", normalized.astype(np.float32))
            rec.update(status="accepted", reason=None, transform=transform.to_dict(),
                       normalization=norm.to_dict(), weight=float(weight),
                       star_ratio=float(star_ratio) if np.isfinite(star_ratio) else None,  # NaN = unknown; keep JSON valid
                       noise_ref_units=float(sigma_eq))
            if self.m["reference"] is None:
                with self._locked():
                    self.m["reference"] = ref
                self.m["reference"] = ref
        except CalibrationError as exc:
            rec["status"], rec["reason"] = "failed", f"calibration: {exc}"
            return self._store_sub(rec)
        except (OSError, ValueError) as exc:
            rec["status"], rec["reason"] = "failed", str(exc)
            return self._store_sub(rec)
        finally:
            rec["process_s"] = round(time.time() - t0, 3)
        self._store_sub(rec)
        if integrate_now is None:
            integrate_now = self.m["live"].get("write_outputs", True)
        if integrate_now:
            n = len(self.accepted_ids())
            live = LiveParams.from_dict(self.m["live"])
            if n <= live.full_restack_limit or n % max(1, live.full_restack_every) == 0:
                self.integrate()
            else:
                self.live_update(sid)
        return self.m["subs"][sid]

    def _star_ratio(self, aligned: np.ndarray, ref: dict) -> float:
        """Median flux ratio (frame / reference) of stars matched on the reference grid."""
        try:
            st = detect_stars(luminance(aligned))
        except Exception:
            return float("nan")
        ref_arr = np.asarray(ref["stars"])
        if len(st) < 5 or len(ref_arr) < 5:
            return float("nan")
        tree = cKDTree(ref_arr[:, :2])
        d, j = tree.query(st.xy(), distance_upper_bound=2.0)
        ok = np.isfinite(d)
        if ok.sum() < 5:
            return float("nan")
        ratios = st.flux[ok] / np.maximum(ref_arr[j[ok], 2], 1e-9)
        return float(np.median(ratios))

    def _store_sub(self, rec: dict) -> dict:
        with self._locked():
            self.m["subs"][rec["id"]] = rec
            self._event("sub", member=rec["member"], sub=rec["id"], status=rec["status"], reason=rec["reason"])
        return rec

    # ------------------------------------------------------------ integration
    def _frames(self, ids):
        return [np.load(self.root / "cache" / f"{sid}.npy", mmap_mode="r") for sid in ids]

    def integrate(self) -> dict:
        ids = self.accepted_ids()
        if not ids:
            raise SessionError("no accepted subs to integrate", 409)
        params = IntegrationParams.from_dict(self.m["integration"])
        weights = [self.m["subs"][sid]["weight"] for sid in ids]
        t0 = time.time()
        res = integrate(self._frames(ids), weights, params)
        np.save(self.root / "outputs" / "master_linear.npy", res.image)
        with self._locked():
            for sid, frac in zip(ids, res.rejected_fraction):
                self.m["subs"][sid]["rejected_pixel_fraction"] = round(float(frac), 5)
                self.m["subs"][sid]["integrated"] = True
            self.m["version"] += 1
            self.m["last_integration"] = {
                "at": _now(), "subs": len(ids), "seconds": round(time.time() - t0, 3), "mode": "full",
                "params": params.to_dict(), "version": self.m["version"],
                "coverage_max": int(res.coverage.max()),
            }
            self._event("integrate", subs=len(ids), version=self.m["version"])
        self._running = None
        outputs = self._write_outputs(res.image) if self.m["live"].get("write_outputs", True) else {}
        return {**self.m["last_integration"], "outputs": outputs}

    def live_update(self, sid: str) -> dict:
        """Cheap incremental update: add one frame to a running clipped mean."""
        if self._running is None:
            ids = [i for i in self.accepted_ids() if i != sid]
            shape = tuple(self.m["reference"]["shape"]) + (3,)
            self._running = RunningStack(shape)
            for i in ids:
                self._running.add(np.load(self.root / "cache" / f"{i}.npy"), self.m["subs"][i]["weight"])
        frame = np.load(self.root / "cache" / f"{sid}.npy")
        frac = self._running.add(frame, self.m["subs"][sid]["weight"])
        image = self._running.mean()
        np.save(self.root / "outputs" / "master_linear.npy", image)
        with self._locked():
            self.m["subs"][sid]["rejected_pixel_fraction"] = round(frac, 5)
            self.m["version"] += 1
            self.m["last_integration"] = {"at": _now(), "subs": self._running.count, "mode": "running",
                                          "version": self.m["version"]}
        outputs = self._write_outputs(image)
        return {**self.m["last_integration"], "outputs": outputs}

    # ------------------------------------------------------------ outputs
    def _clear_outputs(self) -> None:
        out = self.root / "outputs"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True, exist_ok=True)

    def _meta(self) -> dict:
        contrib = [c for c in self.contributions() if c["subs_in_stack"] > 0]
        ids = self.accepted_ids()
        exposure = sum((self.m["subs"][i]["header"] or {}).get("exptime", 0) for i in ids)
        params = self.m["integration"]
        hist = [
            "Calibrated (when masters provided), debayered (bilinear), star-registered (triangle match, affine).",
            "Normalized to reference: per-channel background offset and star-flux scale.",
            f"Rejection {params['rejection']} kl={params['kappa_low']} kh={params['kappa_high']}; weights {params['weighting']}.",
            "Linear data. No stretch applied.",
        ]
        return {
            "object": self.m["name"], "ncombine": len(ids), "exptime": float(exposure),
            "reference": (self.m["reference"] or {}).get("sub"), "version": self.m["version"],
            "session": self.m["id"],
            "contributors": [{"name": c["name"], "subs": c["subs_in_stack"], "exposure_s": c["exposure_s"],
                              "weight_pct": c["weight_pct"]} for c in contrib],
            "history": hist,
        }

    def _write_outputs(self, image: np.ndarray) -> dict:
        out = self.root / "outputs"
        out.mkdir(exist_ok=True)
        paths = {"fits": str(write_master_fits(out / "master.fits", image, meta=self._meta()))}
        paths.update(self.render(image))
        return paths

    def linear_master(self) -> np.ndarray:
        p = self.root / "outputs" / "master_linear.npy"
        if not p.exists():
            raise SessionError("no master yet", 404)
        return np.load(p)

    def render(self, image: np.ndarray | None = None) -> dict:
        """(Re)apply the stored stretch parameters to the linear master."""
        if image is None:
            image = self.linear_master()
        params = StretchParams.from_dict(self.m["stretch"])
        display, report = apply_stretch(image, params)
        out = self.root / "outputs"
        desc = json.dumps({"stretch": params.to_dict(), "version": self.m["version"]})
        paths = {
            "tiff16": str(write_tiff16(out / "master_stretched.tif", display, description=desc)),
            "png16": str(write_png16(out / "master_stretched_16bit.png", display)),
            "jpeg": str(write_jpeg(out / "master_share.jpg", display)),
            "preview": str(write_preview_png(out / "preview.png", display)),
        }
        with self._locked():
            self.m["last_render"] = {"at": _now(), "version": self.m["version"], "report": report.to_dict(),
                                     "balance": channel_balance(display)}
        return paths

    def set_stretch(self, **changes) -> dict:
        merged = {**self.m["stretch"], **changes}
        params = StretchParams.from_dict(merged)  # validates
        with self._locked():
            self.m["stretch"] = params.to_dict()
            self._event("stretch", changes=changes)
        result = {"stretch": params.to_dict()}
        if (self.root / "outputs" / "master_linear.npy").exists():
            result["outputs"] = self.render()
        return result

    # ------------------------------------------------------------ reporting
    def contributions(self) -> list[dict]:
        subs = self.m["subs"]
        total_w = sum(s["weight"] for s in subs.values() if s["status"] == "accepted") or 1.0
        rows = []
        for mid, mem in self.m["members"].items():
            mine = [s for s in subs.values() if s["member"] == mid]
            acc = [s for s in mine if s["status"] == "accepted"]
            rej = [s for s in mine if s["status"] in ("rejected", "failed")]
            wd = [s for s in mine if s["status"] == WITHDRAWN]
            exp = sum((s["header"] or {}).get("exptime", 0) for s in acc)
            fracs = [s["rejected_pixel_fraction"] for s in acc if s.get("rejected_pixel_fraction") is not None]
            rows.append({
                "member": mid, "name": mem["name"], "status": mem["status"], "subs_on_leave": mem["subs_on_leave"],
                "submitted": len(mine), "subs_in_stack": len(acc), "rejected": len(rej), "withdrawn": len(wd),
                "exposure_s": float(exp), "minutes": round(exp / 60.0, 2),
                "weight_pct": round(100.0 * sum(s["weight"] for s in acc) / total_w, 2) if acc else 0.0,
                "mean_pixel_rejection": round(float(np.mean(fracs)), 5) if fracs else None,
                "rejections": [{"sub": s["id"], "file": s["filename"], "reason": s["reason"]} for s in rej],
            })
        rows.sort(key=lambda r: -r["exposure_s"])
        return rows

    def status(self) -> dict:
        subs = self.m["subs"].values()
        counts = {}
        for s in subs:
            counts[s["status"]] = counts.get(s["status"], 0) + 1
        outputs = {}
        for name, fname in (("fits", "master.fits"), ("tiff16", "master_stretched.tif"),
                            ("png16", "master_stretched_16bit.png"), ("jpeg", "master_share.jpg"),
                            ("preview", "preview.png")):
            if (self.root / "outputs" / fname).exists():
                outputs[name] = fname
        return {
            "id": self.m["id"], "name": self.m["name"], "party_id": self.m.get("party_id"),
            "version": self.m["version"], "counts": counts,
            "reference": {k: v for k, v in (self.m["reference"] or {}).items() if k != "stars"} or None,
            "integration": self.m["integration"], "stretch": self.m["stretch"], "live": self.m["live"],
            "last_integration": self.m["last_integration"], "last_render": self.m.get("last_render"),
            "members": list(self.m["members"].values()), "contributions": self.contributions(),
            "outputs": outputs,
        }
