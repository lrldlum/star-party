"""Live View post-process framework: gradient, stretch, and an untouched raw stack.

Each metric test states the failure on the raw frame and the pass after the step.
The running-stack file bytes are compared before and after a publish.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from app.engine.postprocess.gradient import extract_background
from app.engine.postprocess.linear import load_linear_copy
from app.engine.postprocess.publish import publish_processed
from app.engine.postprocess.runner import run_chain
from app.engine.postprocess.settings import apply_patch, defaults, normalize
from app.engine.postprocess.stretch_step import autostretch
from app.engine.postprocess.urls import choose_live_preview


def _column_slope(plane: np.ndarray) -> float:
    """Absolute per-sample slope of the background along x, stars rejected."""
    cols = []
    for x in range(0, plane.shape[1], 4):
        col = plane[:, x]
        col = col[np.isfinite(col)]
        if col.size < 8:
            continue
        med = float(np.median(col))
        mad = float(np.median(np.abs(col - med))) * 1.4826 + 1e-6
        bg = col[col < med + 3.0 * mad]
        cols.append(float(np.median(bg if bg.size else col)))
    xs = np.arange(len(cols), dtype=np.float64)
    slope = float(np.polyfit(xs, np.asarray(cols), 1)[0])
    return abs(slope)


def _gradient_frame():
    rng = np.random.default_rng(0)
    h, w = 160, 200
    yy, xx = np.mgrid[0:h, 0:w]
    x = xx / (w - 1)
    y = yy / (h - 1)
    base = 100.0 + 80.0 * x + 40.0 * y + 25.0 * x * x
    plane = base + rng.normal(0, 0.8, (h, w))
    for sx, sy, amp in ((40, 30, 500), (120, 90, 900), (70, 140, 300)):
        r2 = (xx - sx) ** 2 + (yy - sy) ** 2
        plane = plane + amp * np.exp(-r2 / (2 * 1.7 ** 2))
    image = np.stack([plane, plane * 0.8 + 15.0, plane * 1.15 - 8.0], axis=-1).astype(np.float32)
    return image


def test_gradient_residual_drops_and_input_is_unchanged():
    """Fail-before: the raw frame's background slope is large.
    Pass-after: polynomial subtraction leaves less than a fifth of that slope.
    """
    image = _gradient_frame()
    original = image.copy()
    before = _column_slope(image[..., 0])
    assert before > 1.0  # the gradient is present; a flat frame would fail here
    out, report = extract_background(image, {"enabled": True, "strength": 1.0, "order": 2, "method": "polynomial"})
    after = _column_slope(out[..., 0])
    assert after < 1.0
    assert after < before * 0.2
    assert np.array_equal(image, original)
    assert report["channels"][0]["fitted"] is True
    # Stars are still stars: the brightest pixel is not flattened into the sky.
    assert float(np.nanmax(out[..., 0])) > float(np.nanmedian(out[..., 0])) + 100


def test_extended_galaxy_is_not_eaten_by_the_background_fit():
    """Fail-before: a low-order fit treats faint arms as sky and digs a dark ring.
    Pass-after: the ring stays within about 1 sigma of the corner sky, and the core remains.
    """
    rng = np.random.default_rng(2)
    h, w = 220, 260
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    x = xx / (w - 1)
    y = yy / (h - 1)
    base = 90.0 + 80.0 * x + 20.0 * y + 15.0 * x * x
    cy, cx = h / 2.0, w / 2.0
    r2 = (yy - cy) ** 2 + (xx - cx) ** 2
    arms = 45.0 * np.exp(-r2 / (2 * 48.0 ** 2))
    core = 250.0 * np.exp(-r2 / (2 * 10.0 ** 2))
    plane = base + arms + core + rng.normal(0, 0.6, (h, w))
    for sx, sy, amp in ((24, 28, 280), (230, 36, 320), (30, 190, 240)):
        plane = plane + amp * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / (2 * 1.5 ** 2))
    image = np.repeat(plane[..., None], 3, axis=2).astype(np.float32)
    original = image.copy()
    out, report = extract_background(image, {"enabled": True, "strength": 1.0, "order": 2, "method": "polynomial"})
    done = out[..., 0]
    corners = np.concatenate([
        done[:22, :22].ravel(), done[:22, -22:].ravel(), done[-22:, :22].ravel(), done[-22:, -22:].ravel(),
    ])
    sky = float(np.median(corners))
    sigma = 1.4826 * float(np.median(np.abs(corners - sky)))
    rr = np.hypot(yy - cy, xx - cx)
    ring = (rr >= 32) & (rr < 55)
    local = float(np.median(done[ring]))
    # The uncorrected arms sit ~25 above the sky. A fit that swallows them leaves the ring
    # at or below the sky. The guard keeps it from going more than ~1 sigma under.
    assert local >= sky - 1.25 * max(sigma, 1e-3)
    assert float(np.median(done[rr < 8])) > sky + 80
    assert report["channels"][0]["fitted"] is True
    assert np.array_equal(image, original)
    assert _column_slope(done) < _column_slope(plane) * 0.35


def test_rbf_gradient_also_flattens():
    image = _gradient_frame()
    before = _column_slope(image[..., 1])
    assert before > 1.0
    out, _report = extract_background(image, {"enabled": True, "strength": 1.0, "order": 2, "method": "rbf"})
    after = _column_slope(out[..., 1])
    assert after < before * 0.35


def test_stretch_lifts_the_sky_and_arcsinh_keeps_colour():
    """Fail-before: linear sky is a few percent of the peak, so the frame looks black.
    Pass-after: STF puts the sky near the live-view target, and arcsinh keeps R/G.
    """
    rng = np.random.default_rng(1)
    linear = np.full((64, 64, 3), 40.0, np.float32) + rng.normal(0, 2.0, (64, 64, 3)).astype(np.float32)
    linear[30:45, 30:45] = (6000, 6000, 6000)
    snapshot = linear.copy()
    peak = float(np.percentile(linear[..., 0], 99.9))
    sky_frac = float(np.median(linear[..., 0])) / peak
    assert sky_frac < 0.05  # unstretched: the sky is crushed

    shown, detail = autostretch(linear, {"enabled": True, "strength": 1.0, "arcsinh": False, "saturation": 1.0})
    assert detail["mode"] == "stf"
    assert 0.08 <= float(np.median(shown[..., 0])) <= 0.32
    assert np.array_equal(linear, snapshot)

    colour = np.full((48, 48, 3), 30.0, np.float32)
    colour[20:28, 20:28, 0] = 2000
    colour[20:28, 20:28, 1] = 500
    colour[20:28, 20:28, 2] = 250
    raw_ratio = 2000 / 500
    kept, info = autostretch(colour, {"enabled": True, "strength": 1.0, "arcsinh": True, "saturation": 1.0})
    assert info["mode"] == "arcsinh"
    ratio = float(kept[24, 24, 0] / kept[24, 24, 1])
    assert abs(ratio - raw_ratio) / raw_ratio < 0.02
    mild = np.full((48, 48, 3), 30.0, np.float32)
    mild[20:28, 20:28] = (800, 500, 420)
    plain, _ = autostretch(mild, {"enabled": True, "strength": 1.0, "arcsinh": True, "saturation": 1.0})
    rich, _ = autostretch(mild, {"enabled": True, "strength": 1.0, "arcsinh": True, "saturation": 1.8})
    chroma = lambda im: abs(float(im[24, 24, 0] - im[24, 24, 1]))
    assert chroma(plain) > 0.02
    # 1.8x saturation must move the colour, not leave the pixel alone.
    assert chroma(rich) > chroma(plain) * 1.1


def test_runner_skips_disabled_steps():
    image = _gradient_frame()
    settings = defaults()
    settings["steps"]["stretch"]["enabled"] = True
    out, report = run_chain(image, settings)
    assert [row["name"] for row in report["steps"]] == ["stretch"]
    assert report["domain"] == "display"
    assert float(np.median(out)) < 2.0  # display-referred, not the linear ~100 sky
    assert "seconds" in report


def _write_running(root: Path, image: np.ndarray) -> Path:
    cache = root / "cache"
    cache.mkdir(parents=True)
    path = cache / "live_running.npz"
    ones = np.ones(image.shape, np.float64)
    meta = json.dumps({"ids": ["a", "b", "c", "d"], "count": 4})
    np.savez(path, sum_w=ones, sum_wx=image.astype(np.float64), sum_wxx=image.astype(np.float64) ** 2, meta=np.array(meta))
    (root / "manifest.json").write_text(json.dumps({
        "subs": {"a": {"status": "accepted"}, "b": {"status": "accepted"},
                 "c": {"status": "accepted"}, "d": {"status": "accepted"}},
    }))
    master = root / "outputs"
    master.mkdir()
    np.save(master / "master_linear.npy", np.zeros((4, 4, 3), np.float32))
    return path


def test_running_stack_bytes_do_not_change(tmp_path):
    """The raw stack file is identical after a processed preview is written."""
    image = _gradient_frame()
    path = _write_running(tmp_path, image)
    master = tmp_path / "outputs" / "master_linear.npy"
    raw_before = path.read_bytes()
    master_before = master.read_bytes()
    settings = defaults()
    settings["steps"]["gradient"]["enabled"] = True
    settings["steps"]["stretch"]["enabled"] = True
    settings["view"] = "processed"
    result = publish_processed(tmp_path, settings=settings, subs=4, force=True)
    assert result["ran"] is True
    assert path.read_bytes() == raw_before
    assert master.read_bytes() == master_before
    assert (tmp_path / "outputs" / "processed_preview.png").is_file()
    assert (tmp_path / "outputs" / "processed_preview.jpg").is_file()
    assert (tmp_path / "outputs" / "processed_stf.npz").is_file()
    loaded = load_linear_copy(tmp_path)
    assert loaded.shape == image.shape
    assert path.read_bytes() == raw_before


def test_throttle_keeps_the_last_good_frame(tmp_path):
    image = _gradient_frame()
    _write_running(tmp_path, image)
    settings = defaults()
    settings["steps"]["stretch"]["enabled"] = True
    settings["every_n_frames"] = 5
    settings["min_interval_s"] = 60
    first = publish_processed(tmp_path, settings=settings, subs=4, now=1_000.0, force=True)
    assert first["ran"] is True
    jpg = (tmp_path / "outputs" / "processed_preview.jpg").read_bytes()
    second = publish_processed(tmp_path, settings=settings, subs=5, now=1_010.0)
    assert second["ran"] is False and second["reason"] == "throttled"
    assert (tmp_path / "outputs" / "processed_preview.jpg").read_bytes() == jpg
    third = publish_processed(tmp_path, settings=settings, subs=9, now=1_020.0)
    assert third["ran"] is True and third["version"] == 2


def test_a_failed_rerun_keeps_the_last_good_image(tmp_path, monkeypatch):
    image = _gradient_frame()
    _write_running(tmp_path, image)
    settings = defaults()
    settings["steps"]["stretch"]["enabled"] = True
    publish_processed(tmp_path, settings=settings, subs=4, force=True)
    jpg = (tmp_path / "outputs" / "processed_preview.jpg").read_bytes()

    def boom(*_a, **_k):
        raise RuntimeError("gpu fell over")

    monkeypatch.setattr("app.engine.postprocess.publish.run_chain", boom)
    failed = publish_processed(tmp_path, settings=settings, subs=8, force=True)
    assert failed["ran"] is False and failed["kept"] is True
    assert (tmp_path / "outputs" / "processed_preview.jpg").read_bytes() == jpg


def test_processed_url_keeps_the_version_query(tmp_path, monkeypatch):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    root = tmp_path / "stack"
    image = _gradient_frame()
    _write_running(root, image)
    settings = defaults()
    settings["view"] = "raw"
    settings["steps"]["stretch"]["enabled"] = True
    from app.engine.postprocess.settings import write_stack_settings
    write_stack_settings(root, settings)
    publish_processed(root, settings=settings, subs=4, force=True)
    raw = choose_live_preview("abc123", root, 7)
    assert raw["preview_view"] == "raw"
    assert raw["preview_url"].startswith("/api/stacks/abc123/live/preview.jpg?v=7&t=")
    assert "v=7" in raw["preview_url"]
    settings["view"] = "processed"
    write_stack_settings(root, settings)
    shown = choose_live_preview("abc123", root, 7)
    assert shown["preview_view"] == "processed"
    assert "/live/processed.jpg?v=1&t=" in shown["preview_url"]
    assert shown["raw_preview_url"].startswith("/api/stacks/abc123/live/preview.jpg?v=7&t=")


def test_a_smooth_ramp_is_not_mistaken_for_a_star_field():
    """Float32 dust used to dilate into a mask that left no sky samples."""
    h, w = 240, 320
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)
    base = 4000.0 + 80.0 * xx[None, :] + 20.0 * yy[:, None]
    image = np.stack([base, base, base], axis=-1)
    _out, report = extract_background(image, {"enabled": True, "strength": 1.0, "order": 2})
    assert report["channels"][0]["fitted"] is True
    assert report["channels"][0]["samples"] >= 8
    assert report.get("skipped") is not True


def test_dense_stars_on_a_large_frame_still_fit():
    """A 4000x6000 field of stars used to dilate the mask across the frame.

    Fail-before: that mask left no sky tile, so every channel came back fitted false.
    Pass-after: a 4 px star mask leaves enough sky and the gradient is fitted.
    """
    h, w = 4000, 6000
    rng = np.random.default_rng(3)
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)
    plane = (80.0 + 50.0 * xx)[None, :] + (12.0 * yy)[:, None]
    plane = plane + rng.normal(0.0, 0.4, (h, w)).astype(np.float32)
    plane[16::32, 16::32] += np.float32(1200)
    plane[17::32, 16::32] += np.float32(500)
    plane[16::32, 17::32] += np.float32(500)
    image = np.repeat(plane[..., None], 3, axis=2)
    before = _column_slope(plane)
    out, report = extract_background(image, {"enabled": True, "strength": 1.0, "order": 2, "method": "polynomial"})
    assert report["channels"][0]["fitted"] is True
    assert report.get("skipped") is not True
    assert _column_slope(out[..., 0]) < before * 0.35


def test_a_bright_centre_is_not_dug_below_the_corners():
    """A quadratic fit through a masked galaxy bows up in the hole and digs it.

    Fail-before: the centre of the frame comes out darker than the corners.
    Pass-after: the object stays at least as bright as the corner sky.
    """
    h, w = 360, 440
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    x = xx / (w - 1) - 0.5
    y = yy / (h - 1) - 0.5
    sky = 1000.0 + 900.0 * (x * x + y * y)
    r2 = (yy - h / 2.0) ** 2 + (xx - w / 2.0) ** 2
    galaxy = 500.0 * np.exp(-r2 / (2.0 * 42.0 ** 2))
    rng = np.random.default_rng(4)
    plane = (sky + galaxy + rng.normal(0, 3.0, (h, w))).astype(np.float32)
    image = np.repeat(plane[..., None], 3, axis=2)
    out, report = extract_background(image, {"enabled": True, "strength": 1.0, "order": 3, "method": "polynomial"})
    assert report["channels"][0]["fitted"] is True
    done = out[..., 0]
    corners = np.concatenate([
        done[:36, :36].ravel(), done[:36, -36:].ravel(),
        done[-36:, :36].ravel(), done[-36:, -36:].ravel(),
    ])
    corner = float(np.median(corners))
    centre = float(np.median(done[h // 2 - 40:h // 2 + 40, w // 2 - 40:w // 2 + 40]))
    assert centre >= corner
    shown, _detail = autostretch(out, {"enabled": True, "strength": 1.0})
    shown_c = shown[..., 1]
    corner_d = float(np.median(np.concatenate([
        shown_c[:36, :36].ravel(), shown_c[:36, -36:].ravel(),
        shown_c[-36:, :36].ravel(), shown_c[-36:, -36:].ravel(),
    ])))
    centre_d = float(np.median(shown_c[h // 2 - 40:h // 2 + 40, w // 2 - 40:w // 2 + 40]))
    assert centre_d >= corner_d


def test_channels_share_the_luminance_sky_samples():
    """A chromatic gradient used to keep different tiles per channel.

    Fail-before: red and green kept a few dozen samples and blue kept hundreds.
    Pass-after: every channel is fitted on the same luminance sample set.
    """
    h, w = 180, 220
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    x = xx / (w - 1)
    y = yy / (h - 1)
    base = 100.0 + 40.0 * x + 12.0 * y
    image = np.stack([
        base * (1.0 + 0.05 * x),
        base,
        base * (1.0 - 0.05 * y),
    ], axis=-1).astype(np.float32)
    _out, report = extract_background(image, {"enabled": True, "strength": 1.0, "order": 2})
    counts = [ch["samples"] for ch in report["channels"]]
    assert report["channels"][0]["fitted"] is True
    assert counts[0] == counts[1] == counts[2]
    assert counts[0] >= 8
    assert report["relaxed"] is False


def test_relaxed_samples_still_skip_the_object_ellipse():
    """Stars dense enough to miss the strict cut must not then sample the galaxy."""
    h, w = 480, 480
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    plane = 80.0 + 20.0 * (xx / w) + 6.0 * (yy / h)
    cy, cx = h / 2.0, w / 2.0
    r2 = (yy - cy) ** 2 + (xx - cx) ** 2
    plane = plane + 220.0 * np.exp(-r2 / (2 * 36.0 ** 2))
    # One star per ~20 px tile. Dilated, that is enough to miss the 2% cut
    # and not enough to miss the relaxed cut.
    plane[10::20, 10::20] += np.float32(900)
    image = np.repeat(plane[..., None], 3, axis=2)
    out, report = extract_background(image, {"enabled": True, "strength": 1.0, "order": 2})
    assert report["relaxed"] is True
    assert report["channels"][0]["fitted"] is True
    assert report["channels"][0]["relaxed"] is True
    done = out[..., 0]
    core = float(np.median(done[int(cy) - 6:int(cy) + 6, int(cx) - 6:int(cx) + 6]))
    sky = float(np.median(done[:30, :30]))
    assert core > sky + 80


def test_unfittable_background_is_skipped_with_a_reason():
    image = np.full((64, 80, 3), np.nan, np.float32)
    out, report = extract_background(image, {"enabled": True, "strength": 1.0, "order": 2})
    assert report["skipped"] is True
    assert report["reason"] == "too few sky samples"
    assert report["channels"][0]["fitted"] is False
    assert np.isnan(out).all()
    _shown, chain = run_chain(image, {"steps": {"gradient": {"enabled": True, "strength": 1.0}}})
    assert chain["ok"] is False
    assert "too few sky samples" in str(chain.get("reason"))


def test_uint8_preview_turns_nan_into_black():
    from app.engine.outputs import to_uint8
    raw = np.array([0.0, 0.5, np.nan, 2.0], np.float32)
    out = to_uint8(raw)
    assert out.dtype == np.uint8
    assert out.tolist() == [0, 128, 0, 255]


def test_linear_copy_is_float32_and_keeps_nodata(tmp_path):
    image = np.full((80, 90, 3), 12.0, np.float32)
    path = _write_running(tmp_path, image)
    with np.load(path) as z:
        weight = np.array(z["sum_w"])
        total = np.array(z["sum_wx"])
        square = np.array(z["sum_wxx"])
        meta = z["meta"]
    weight[0, 0, 0] = 0
    np.savez(path, sum_w=weight, sum_wx=total, sum_wxx=square, meta=meta)
    loaded = load_linear_copy(tmp_path)
    assert loaded.dtype == np.float32
    assert np.isnan(loaded[0, 0, 0])
    assert abs(float(loaded[10, 10, 1]) - 12.0) < 1e-3


def test_a_step_error_is_not_published_as_ok(tmp_path, monkeypatch):
    image = _gradient_frame()
    _write_running(tmp_path, image)
    settings = defaults()
    settings["steps"]["stretch"]["enabled"] = True
    publish_processed(tmp_path, settings=settings, subs=4, force=True)
    jpg = (tmp_path / "outputs" / "processed_preview.jpg").read_bytes()

    def boom(*_a, **_k):
        raise RuntimeError("tile failed")

    monkeypatch.setattr("app.engine.postprocess.gradient.extract_background", boom)
    settings["steps"]["gradient"]["enabled"] = True
    failed = publish_processed(tmp_path, settings=settings, subs=8, force=True)
    assert failed["ran"] is False and failed["kept"] is True
    state = json.loads((tmp_path / "outputs" / "processed_state.json").read_text())
    assert state["ok"] is False
    assert "tile failed" in state["error"]
    assert (tmp_path / "outputs" / "processed_preview.jpg").read_bytes() == jpg


def test_a_skipped_step_still_publishes(tmp_path, monkeypatch):
    image = _gradient_frame()
    _write_running(tmp_path, image)

    def skip(src, _step, _ctx):
        return src, {"skipped": True, "reason": "too few sky samples"}

    monkeypatch.setattr("app.engine.postprocess.gradient.extract_background", skip)
    settings = defaults()
    settings["steps"]["gradient"]["enabled"] = True
    settings["steps"]["stretch"]["enabled"] = True
    result = publish_processed(tmp_path, settings=settings, subs=4, force=True)
    assert result["ran"] is True and result["kept"] is False
    state = json.loads((tmp_path / "outputs" / "processed_state.json").read_text())
    assert state["ok"] is True
    assert state["skipped"] == ["gradient"]
    assert (tmp_path / "outputs" / "processed_preview.jpg").is_file()


def test_gaia_network_defaults_off():
    assert defaults()["network"] is False
    assert normalize({"view": "processed"})["network"] is False
    assert apply_patch(defaults(), {"network": True})["network"] is True


def test_settings_reject_a_bad_strength_and_merge_a_toggle():
    try:
        normalize({"steps": {"gradient": {"strength": 4}}})
        raised = False
    except ValueError:
        raised = True
    assert raised
    merged = apply_patch(defaults(), {"view": "processed", "steps": {"gradient": {"enabled": True, "strength": 0.4}}})
    assert merged["view"] == "processed"
    assert merged["steps"]["gradient"]["enabled"] is True
    assert merged["steps"]["gradient"]["strength"] == 0.4
    assert merged["steps"]["stretch"]["enabled"] is False
