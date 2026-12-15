from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pytest
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales

from app.engine import final_reprocess as rebuild
from app.engine.session import StackSession


def _light(session, sid, name, scale, *, bayer=False):
    grid = WCS(naxis=2)
    grid.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    grid.wcs.crval = [23, 45]
    grid.wcs.crpix = [8.5, 8.5]
    grid.wcs.cdelt = [-scale / 3600, scale / 3600]
    header = grid.to_header()
    header["FILTER"] = name
    header["EXPTIME"] = 30
    if bayer:
        header["BAYERPAT"] = "RGGB"
    data = np.broadcast_to(100 + np.arange(16) - 7.5, (16, 16)).astype(np.float32)
    fits.writeto(session._raw_path(sid), data, header)
    session.m["subs"][sid] = {"id": sid, "status": "accepted", "member": "m", "rig": "default"}


def _session(root):
    session = StackSession.create(root, live={"cosmetic": False})
    session.join("m")
    (root / "raw").mkdir()
    _light(session, "mono", "Ha", 1)
    _light(session, "color", "Clear", 2, bayer=True)
    _light(session, "fine", "Ha", 1)
    session.m["reference"] = {"sub": "mono"}
    session._save()
    bias = root / "bias.fits"
    fits.writeto(bias, np.full((16, 16), 10, dtype=np.float32))
    session.set_calibration("m", bias=[bias])
    return session


def test_final_reprocess_outputs_and_idempotence(tmp_path, capsys, monkeypatch):
    with TemporaryDirectory(dir=tmp_path) as temporary:
        root = Path(temporary)
        session = _session(root)
        raw = {p: p.read_bytes() for p in (root / "raw").iterdir()}
        manifest = (root / "manifest.json").read_bytes()
        monkeypatch.setattr("sys.argv", ["final_reprocess", str(root)])
        with monkeypatch.context() as patch:
            def fail_accelerator():
                pytest.fail("Final reprocess requested a GPU")

            patch.setattr("app.engine.gpu.accelerator", fail_accelerator)
            assert rebuild.main() == 0
        destination = Path(capsys.readouterr().out.strip())
        assert {p.relative_to(destination).as_posix() for p in destination.rglob("*.fits")} == {
            "party/master.fits", "party/Ha.fits", "party/color-L.fits",
            "party/R.fits", "party/G.fits", "party/B.fits",
            "wide/master.fits", "wide/Ha.fits", "wide/color-L.fits",
            "wide/R.fits", "wide/G.fits", "wide/B.fits",
            "detail/master.fits", "detail/Ha.fits",
        }
        for path in destination.rglob("*.fits"):
            data, header = fits.getdata(path, header=True)
            assert data.dtype.kind == "f" and data.dtype.itemsize == 4
            assert header["BITPIX"] == -32
            assert header["LAYER"] == path.parent.name
            assert header["SESSION"] == session.m["id"]
            assert header["EXPTIME"] == 30 * header["NCOMBINE"]
            assert "Final reprocess from retained raw" in header["HISTORY"][0]
            assert WCS(header).has_celestial
            scale = proj_plane_pixel_scales(WCS(header).celestial) * 3600
            np.testing.assert_allclose(scale, 2 if path.parent.name == "wide" else 1)
        ha = fits.getdata(destination / "detail" / "Ha.fits")
        np.testing.assert_allclose(ha[2:-2, 2:-2], 90, atol=0.01)
        assert fits.getdata(destination / "party" / "master.fits").shape[0] == 3

        original = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in destination.rglob("*.fits")}
        assert rebuild.final_reprocess(root) == destination
        assert {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in original} == original
        assert {p: p.read_bytes() for p in raw} == raw
        assert (root / "manifest.json").read_bytes() == manifest
    assert not root.exists()


def test_final_reprocess_resumes_with_prepared_subs(tmp_path, monkeypatch):
    session = _session(tmp_path)
    original = rebuild._write_layer

    def interrupt(folder, subs, session, layer, reference, signature):
        if layer == "wide":
            raise KeyboardInterrupt
        original(folder, subs, session, layer, reference, signature)

    with monkeypatch.context() as patch:
        patch.setattr(rebuild, "_write_layer", interrupt)
        with pytest.raises(KeyboardInterrupt):
            rebuild.final_reprocess(session.root)
    assert len(list((session.root / "final_reprocess").rglob("*.npz"))) == 3
    monkeypatch.setattr(rebuild, "load_fits", lambda path: pytest.fail(f"Raw reread on resume: {path}"))
    def finish(folder, subs, session, layer, reference, signature):
        assert layer != "party", "Completed party layer was rebuilt"
        original(folder, subs, session, layer, reference, signature)

    monkeypatch.setattr(rebuild, "_write_layer", finish)
    destination = rebuild.final_reprocess(session.root)
    assert (destination / "party" / "master.fits").is_file()
    assert not list((session.root / "final_reprocess").rglob("*.npz"))


def test_final_reprocess_reports_missing_raw(tmp_path):
    session = _session(tmp_path)
    session._raw_path("mono").rename(tmp_path / "offline.fits")
    with pytest.raises(ValueError, match="Missing retained raw FITS.*mono"):
        rebuild.final_reprocess(session.root)
    assert not (session.root / "final_reprocess").exists()
    assert session._raw_path("color").exists()


def test_final_reprocess_uses_current_manual_calibration(tmp_path, monkeypatch):
    from fastapi import UploadFile

    from app.manual_calibration import rig_root, save_selection, selection_path

    monkeypatch.setattr("app.manual_calibration.get_settings", lambda: type("Settings", (), {"data_dir": tmp_path})())
    session = StackSession.create(tmp_path / "stack", live={"cosmetic": False})
    session.join("1")
    (session.root / "raw").mkdir()
    _light(session, "mono", "Ha", 1)
    profile = {"rig_id": 3, "rig_created_at": "test-rig"}
    session.m["subs"]["mono"].update(member="1", rig_profile=profile)
    session._save()
    baseline = rebuild.final_reprocess(session.root)

    root = rig_root("1", 3, profile["rig_created_at"])
    flat = tmp_path / "flat.fits"
    data = np.ones((16, 16), dtype=np.float32)
    data[5:11, 5:11] *= 0.6
    fits.writeto(flat, data, fits.Header({"FILTER": "Ha", "IMAGETYP": "Master Flat"}))
    with flat.open("rb") as stream:
        save_selection(root, "flat", "Ha", "local", True, [UploadFile(stream, filename=flat.name)])
    from app.engine.calibration import CalibrationSet

    calls = []
    apply = CalibrationSet.apply

    def spy(self, light, *args, **kwargs):
        calls.append((self.manual, self.flat is not None, self.bias is None, self.dark is None,
                      self.fit_pedestal, self.hot_pixels is None))
        return apply(self, light, *args, **kwargs)

    monkeypatch.setattr(CalibrationSet, "apply", spy)
    calibrated = rebuild.final_reprocess(session.root)
    assert calibrated != baseline
    assert calls and all(calls)
    assert (calibrated / "party" / "Ha.fits").is_file()
    selection_path(root, "flat", "Ha").unlink()
    assert rebuild.final_reprocess(session.root) == baseline
