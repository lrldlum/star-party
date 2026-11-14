"""Database side of per-filter masters: Sub.channel, TargetMaster rows, one grid for all filters."""

from __future__ import annotations

import numpy as np
import pytest
from astropy.io import fits
from astropy.wcs import WCS
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import processing
from app.db import Base
from app.models import Sub, Target, TargetMaster, User
from app.pipeline.stack import stack_channels
from app.serialize import target_public


def _wcs(shift=0.0):
    w = WCS(naxis=2)
    w.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    w.wcs.crval = [83.82, -5.39]
    w.wcs.crpix = [32.0 + shift, 24.0]
    w.wcs.cdelt = [-1.29 / 3600, 1.29 / 3600]
    return w


def _frame(seed, mono, level, shift=0.0):
    rng = np.random.default_rng(seed)
    shape = (48, 64)
    img = rng.normal(level, 2.0, shape + ((3,) if not mono else ())).astype(np.float32)
    return processing.Frame(img, _wcs(shift), 1.0, mono, 2.5, [])


def test_stack_channels_shares_one_grid():
    frames = {
        "color": [_frame(i, False, 100.0, i * 0.5) for i in range(3)],
        "Ha": [_frame(10 + i, True, 300.0, i * 0.3) for i in range(2)],
        "SII": [],
    }
    results, (wcs, shape) = stack_channels(frames, max_edge=200)
    assert set(results) == {"color", "Ha"}  # empty filter is left out
    assert results["color"].is_color and results["color"].data.shape == shape + (3,)
    assert not results["Ha"].is_color and results["Ha"].data.shape == shape
    # Ha is not mixed into color: color stays near 100, Ha near 300
    assert abs(np.nanmedian(results["color"].data) - 100) < 5
    assert abs(np.nanmedian(results["Ha"].data) - 300) < 10


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    processing.get_settings.cache_clear()
    processing.get_settings().spool_dir.mkdir(parents=True, exist_ok=True)
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False, future=True)() as session:
        yield session
    processing.get_settings.cache_clear()


def test_stack_target_writes_one_master_per_filter(db, monkeypatch):
    store: dict[str, bytes] = {}
    monkeypatch.setattr(processing, "put_bytes", lambda key, data, ct=None: store.__setitem__(key, data))
    monkeypatch.setattr(processing, "_notify", lambda db, target: None)
    justin = User(email="j@example.com", password_hash="x", display_name="Justin")
    ada = User(email="a@example.com", password_hash="x", display_name="Ada")
    target = Target(name="M42", center_ra=83.82, center_dec=-5.39)
    db.add_all([justin, ada, target])
    db.commit()
    frames = {}
    specs = [(justin, None, False, 100.0, 60)] * 3 + [(ada, "Ha 7nm", True, 300.0, 300)] * 2 + [(ada, "O3", True, 200.0, 300)]
    for i, (user, filt, mono, level, exp) in enumerate(specs):
        sub = Sub(user_id=user.id, target_id=target.id, filename=f"s{i}.fits", sha256=f"{i:064d}", size_bytes=1,
                  object_key=f"k{i}", status="accepted", exptime=exp, filter_name=filt, is_mono=mono,
                  bayerpat=None if mono else "RGGB", weight=1.0, ra=83.82, dec=-5.39)
        db.add(sub)
        db.commit()
        frames[sub.id] = _frame(i, mono, level, i * 0.4)
    monkeypatch.setattr(processing, "_load_frame", lambda sub: frames.get(sub.id))
    processing.stack_target(db, target.id)
    rows = {r.channel: r for r in db.scalars(select(TargetMaster).where(TargetMaster.target_id == target.id))}
    assert set(rows) == {"color", "Ha", "OIII"}
    assert (rows["color"].sub_count, rows["Ha"].sub_count, rows["OIII"].sub_count) == (3, 2, 1)
    assert rows["Ha"].total_exposure == 600.0
    assert target.master_key == f"masters/{target.id}/v1.fits"  # primary master = color
    assert rows["Ha"].master_key == f"masters/{target.id}/Ha/v1.fits"
    from io import BytesIO
    with fits.open(BytesIO(store[rows["Ha"].master_key])) as h:
        assert h[0].header["FILTER"] == "Ha" and h[0].header["NCOMBINE"] == 2 and h[0].data.ndim == 2
    with fits.open(BytesIO(store[target.master_key])) as h:
        assert h[0].header["FILTER"] == "OSC" and h[0].header["NCOMBINE"] == 3
    tabs = {t["channel"]: t for t in target_public(db, target)["masters"]}
    assert list(tabs) == ["color", "L", "R", "G", "B", "Ha", "OIII", "SII"]
    assert tabs["SII"]["empty"] and tabs["SII"]["preview_url"] is None
    assert tabs["Ha"]["preview_url"].startswith(f"/api/targets/{target.id}/masters/Ha/preview.png")

    # Ada pulls her OIII sub: the OIII master row goes away on the next restack
    oiii = db.scalar(select(Sub).where(Sub.filter_name == "O3"))
    oiii.status = "withdrawn"
    db.commit()
    processing.stack_target(db, target.id)
    rows = {r.channel for r in db.scalars(select(TargetMaster).where(TargetMaster.target_id == target.id))}
    assert rows == {"color", "Ha"}


def test_apply_prepared_sets_channel():
    sub = Sub()
    prep = processing.Prepared(status="accepted", reason=None, exptime=300.0, info={"filter": "S-II"}, is_mono=True)
    processing._apply_prepared(sub, prep)
    assert sub.channel == "SII"
    prep = processing.Prepared(status="accepted", reason=None, exptime=60.0, info={"filter": "L-eXtreme", "bayerpat": "RGGB"},
                               is_mono=False)
    processing._apply_prepared(sub, prep)
    assert sub.channel == "color"
