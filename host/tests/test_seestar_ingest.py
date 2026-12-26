"""Seestar SMB / folder ingest: Light_ subs in, Stacked_ products out."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from astropy.io import fits

from host.asiair.identify import identify
from host.asiair.import_pick import in_target_folder, light_folder_names, match_target_folder
from host.asiair.names import is_derived_product, is_light_path
from host.asiair.share import DirShare
from host.ingest.folder import FolderWatchSource
from host.ingest.names import is_light_ingest_path


def _write(path: Path, **cards) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    hdu = fits.PrimaryHDU(data=np.ones((4, 4), dtype=np.uint16))
    for key, value in cards.items():
        hdu.header[key] = value
    hdu.writeto(path)


class _Sink:
    def __init__(self) -> None:
        self.frames = []

    def accept(self, frame) -> None:
        self.frames.append(frame)


def test_seestar_paths_keep_lights_and_skip_stacks():
    light = "MyWorks/M 42_sub/Light_M 42_10.0s_IRCUT_20260304-213512.fit"
    stacked = "MyWorks/M 42/Stacked_60_M 42_10.0s_IRCUT_20260304-213512.fit"
    old = "MyWorks/M 81/DSO_Stacked_M81_10.0s_LP_20240101-220000.fit"
    assert is_light_path(light)
    assert is_light_ingest_path(light)
    assert is_derived_product(stacked)
    assert is_derived_product(old)
    assert not is_light_path(stacked)
    assert not is_light_ingest_path(stacked)
    assert identify(stacked, None).frame_type is None
    assert identify(light, None).frame_type == "light"


def test_stacked_header_is_skipped_even_when_imagetyp_says_light(tmp_path: Path):
    path = tmp_path / "odd-name.fit"
    _write(path, IMAGETYP="Light", STACKCNT=1346)
    decision = identify("MyWorks/M 42/odd-name.fit", path.read_bytes()[:5760])
    assert decision.frame_type is None


def test_target_folder_prefers_seestar_sub_directory(tmp_path: Path):
    root = tmp_path / "share"
    (root / "MyWorks" / "M 42").mkdir(parents=True)
    (root / "MyWorks" / "M 42_sub").mkdir(parents=True)
    share = DirShare(root)
    folders = light_folder_names(share, ["MyWorks"])
    assert "M 42_sub" in folders
    assert match_target_folder(folders, "M42") == "M 42_sub"
    assert in_target_folder("MyWorks/M 42_sub/Light_M 42_10.0s_IRCUT_20260304-213512.fit", "M 42_sub")
    assert not in_target_folder("MyWorks/M 42/Stacked_60_M 42_10.0s_IRCUT_20260304-213512.fit", "M 42_sub")


def test_folder_watcher_ingests_seestar_lights_and_skips_stacks(tmp_path: Path):
    works = tmp_path / "MyWorks"
    _write(works / "M 42_sub" / "Light_M 42_10.0s_IRCUT_20260304-213512.fit", IMAGETYP="Light", INSTRUME="Seestar S50")
    _write(works / "M 42" / "Stacked_60_M 42_10.0s_IRCUT_20260304-220000.fit", IMAGETYP="Light", STACKCNT=60)
    sink = _Sink()
    watcher = FolderWatchSource(works, tmp_path / "data", interval_s=0.2, device_name="Seestar")
    watcher._sink = sink
    pulled = watcher.scan_once()
    watcher.stop()
    assert pulled == 1
    assert [frame.name for frame in sink.frames] == ["Light_M 42_10.0s_IRCUT_20260304-213512.fit"]
