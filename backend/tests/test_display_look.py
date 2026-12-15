"""Live-stack display sliders: host only, Dec 6 reset, masters and finals untouched."""

from __future__ import annotations

import hashlib
import inspect
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine.display_look import (
    apply_levels,
    apply_patch,
    chip_text,
    defaults,
    publish_display,
    read_look,
    render_copy,
    schedule_publish,
    write_look,
)
from app.engine.postprocess.deconv import estimate_psf
from app.engine.session import StackSession

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        from fastapi import HTTPException

        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": uid.title()}


def H(user):
    return {"x-test-user": user}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setattr("app.engine.display_look.party_host_id", lambda party_id: "justin" if party_id else None)
    monkeypatch.setattr("app.engine.display_look.schedule_publish", lambda *args, **kwargs: None)
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def _party_stack(client):
    created = client.post("/api/stacks", json={"name": "Orion", "party_id": 7}, headers=H("justin")).json()
    sid = created["id"]
    assert client.post(f"/api/stacks/{sid}/join", headers=H("maya")).status_code == 200
    assert client.post(f"/api/stacks/{sid}/join", headers=H("sam")).status_code == 200
    root = Path(engine_routes.stacks_root()) / sid
    session = StackSession(root)
    with session._locked():
        session.m["members"]["maya"]["host"] = True
        session.m["members"]["maya"]["role"] = "cohost"
    return sid, root


def test_non_host_cannot_set_the_sliders(client):
    sid, root = _party_stack(client)
    body = {"stretch": {"saturation": 1.8}, "noise": {"strength": 0.9}}
    for user in ("maya", "sam"):
        denied = client.put(f"/api/stacks/{sid}/display-look", json=body, headers=H(user))
        assert denied.status_code == 403, denied.text
        assert client.post(f"/api/stacks/{sid}/display-look/reset", headers=H(user)).status_code == 403
        assert client.post(f"/api/stacks/{sid}/display-look/preview", json=body, headers=H(user)).status_code == 403
    assert not (root / "display_look.json").exists()
    allowed = client.put(f"/api/stacks/{sid}/display-look", json=body, headers=H("justin"))
    assert allowed.status_code == 200, allowed.text
    stored = read_look(root)
    assert stored["stretch"]["saturation"] == 1.8
    assert stored["noise"]["strength"] == 0.9
    assert stored["set_by"] == "justin"
    seen = client.get(f"/api/stacks/{sid}/display-look", headers=H("sam"))
    assert seen.status_code == 200
    assert seen.json()["can_edit"] is False
    assert "Stretch set by host" in seen.json()["chip"]
    assert "1.80" in seen.json()["chip"]


def test_reset_restores_the_dec6_defaults(client):
    sid, root = _party_stack(client)
    client.put(
        f"/api/stacks/{sid}/display-look",
        json={
            "stretch": {"strength": 0.4, "black_point": 0.02, "midtone": 0.3, "saturation": 2.0},
            "gradient": {"strength": 0.2},
            "colorcal": {"strength": 0.1},
            "deconv": {"strength": 0.2, "iterations": 2},
            "star_reduction": {"strength": 0.9},
            "noise": {"strength": 0.8},
            "preset": "soft",
        },
        headers=H("justin"),
    )
    reset = client.post(f"/api/stacks/{sid}/display-look/reset", headers=H("justin"))
    assert reset.status_code == 200, reset.text
    look = reset.json()["display_look"]
    assert look["stretch"] == {"strength": 1.0, "black_point": 0.0, "midtone": 0.5, "saturation": 1.15}
    assert look["gradient"]["strength"] == 1.0
    assert look["gradient"]["order"] == 2
    assert look["gradient"]["method"] == "polynomial"
    assert look["colorcal"] == {"strength": 1.0, "fallback": "star-average"}
    assert look["deconv"] == {"strength": 0.6, "iterations": 6, "psf_px": 15}
    assert look["star_reduction"]["strength"] == 0.45
    assert look["noise"]["strength"] == 0.25
    assert look["preset"] == "auto"
    assert read_look(root)["stretch"]["saturation"] == 1.15
    assert inspect.signature(estimate_psf).parameters["size"].default == 15


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _running(root: Path, image: np.ndarray) -> None:
    cache = root / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    ones = np.ones(image.shape, np.float64)
    np.savez(
        cache / "live_running.npz",
        sum_w=ones,
        sum_wx=image.astype(np.float64),
        sum_wxx=image.astype(np.float64) ** 2,
        meta=np.array(json.dumps({"ids": ["a"], "count": 1})),
    )


def _sentinel_masters(root: Path) -> dict[str, str]:
    out = root / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "master_linear.npy": np.array([1, 2, 3, 4], np.float32).tobytes(),
        "master.fits": b"SIMPLE  =                    T / sentinel master",
        "master_stretched.tif": b"II*\x00sentinel-tiff",
        "master_stretched_16bit.png": b"\x89PNG\r\n\x1a\nsentinel-master",
        "master_share.jpg": b"\xff\xd8sentinel-master-jpeg",
        "preview.png": b"\x89PNG\r\n\x1a\nsentinel-preview",
    }
    for name, blob in files.items():
        (out / name).write_bytes(blob)
    (root / "postprocess.json").write_text('{"view": "raw"}\n', encoding="utf-8")
    return {name: hashlib.sha256(blob).hexdigest() for name, blob in files.items()}


def test_sliders_leave_masters_and_finals_byte_identical(tmp_path):
    """Defaults match the Dec 6 chain, and moving the sliders does not rewrite masters or finals."""
    from tools.render_final import _acceptance_settings, render

    acceptance = _acceptance_settings()
    steps = acceptance["steps"]
    assert steps["gradient"]["strength"] == 1.0 and steps["gradient"]["order"] == 2
    assert steps["colorcal"]["strength"] == 1.0
    assert steps["deconv"]["strength"] == 0.6 and steps["deconv"]["iterations"] == 6
    assert steps["stretch"]["saturation"] == 1.15
    assert steps["star_reduction"]["strength"] == 0.45
    assert steps["noise"]["strength"] == 0.25

    from app.engine import synth

    folder = tmp_path / "lights"
    folder.mkdir()
    sky = synth.make_sky(seed=4, n_stars=40, extent_arcsec=280)
    rig = synth.Rig()
    rig.name = "tiny"
    rig.width = 48
    rig.height = 36
    rig.scale = 2.0
    rig.seed = 2
    for index in range(3):
        data = synth.make_light(sky, rig, 30.0, dither=(index * 1.5, -index), index=index + 1)
        synth.write_asiair_fits(folder / f"Light_{index:04d}.fits", data, rig, exptime=30.0, sky=sky, index=index,
                                object_name="IC 342")
    before = tmp_path / "final-before"
    first = render(folder, before, calibrate=False)
    first_hash = {name: _sha(before / name) for name in ("final_16bit.png", "final.jpg", "control_16bit.png", "control.jpg")}

    root = tmp_path / "stack"
    root.mkdir()
    image = np.zeros((48, 64, 3), np.float32)
    image[..., 1] = 0.2
    _running(root, image)
    master_hash = _sentinel_masters(root)
    running_hash = _sha(root / "cache" / "live_running.npz")
    post_hash = _sha(root / "postprocess.json")

    publish_display(root, defaults())
    changed = apply_patch(defaults(), {
        "stretch": {"saturation": 2.2, "black_point": 0.04, "midtone": 0.25, "strength": 0.3},
        "gradient": {"strength": 0.15},
        "colorcal": {"strength": 0.0},
        "deconv": {"strength": 1.0, "iterations": 9},
        "star_reduction": {"strength": 0.05},
        "noise": {"strength": 0.95},
    })
    changed["applied_version"] = 2
    write_look(root, changed)
    publish_display(root, changed)

    for name, digest in master_hash.items():
        assert _sha(root / "outputs" / name) == digest, name
    assert _sha(root / "cache" / "live_running.npz") == running_hash
    assert _sha(root / "postprocess.json") == post_hash
    assert (root / "outputs" / "display_preview.png").is_file()
    assert (root / "outputs" / "display_preview.jpg").is_file()

    after = tmp_path / "final-after"
    second = render(folder, after, calibrate=False)
    second_hash = {name: _sha(after / name) for name in first_hash}
    assert second_hash == first_hash
    assert second["accepted"] == first["accepted"]
    # The acceptance renderer still uses its own defaults, not the display file.
    assert json.loads((before / "render_final.json").read_text())["postprocess"]["steps"]
    assert not list(before.glob("**/display_look.json"))
    assert not list(after.glob("**/display_look.json"))


def test_the_display_preview_stays_large_enough_to_fill_the_stage(tmp_path, monkeypatch):
    """A slider repaint keeps a long side of 1600, or the stack's own size when that is smaller."""
    from PIL import Image

    from app.engine import display_look

    monkeypatch.setattr(display_look, "render_copy", lambda image, look: (image, {}))
    wide = tmp_path / "wide"
    _running(wide, np.zeros((1100, 1800, 3), np.float32))
    assert display_look.publish_display(wide, defaults())["ran"] is True
    with Image.open(wide / "outputs" / "display_preview.jpg") as image:
        assert max(image.size) >= 1600
    small = tmp_path / "small"
    _running(small, np.zeros((36, 48, 3), np.float32))
    display_look.publish_display(small, defaults())
    with Image.open(small / "outputs" / "display_preview.jpg") as image:
        assert max(image.size) == 48


def test_default_levels_do_not_move_pixels_and_debounce_renders_once(tmp_path, monkeypatch):
    image = np.linspace(0, 1, 12, dtype=np.float32).reshape(3, 4)
    rgb = np.stack([image, image, image], axis=-1)
    assert np.allclose(apply_levels(rgb, 0.0, 0.5), rgb)
    shown, _report = render_copy(rgb, defaults())
    assert shown.shape == rgb.shape
    assert float(shown.min()) >= 0 and float(shown.max()) <= 1

    calls = []
    monkeypatch.setattr("app.engine.display_look.publish_display", lambda root, look=None: calls.append(str(root)))
    schedule_publish(tmp_path, delay=0.05)
    schedule_publish(tmp_path, delay=0.05)
    import time
    time.sleep(0.25)
    assert calls == [str(tmp_path)]


def test_chip_names_the_settings_in_use():
    text = chip_text(defaults())
    assert text.startswith("Stretch set by host")
    assert "1.15" in text and "0.45" in text and "0.25" in text and "0.60/6" in text
