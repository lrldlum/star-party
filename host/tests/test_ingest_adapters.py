"""SMB-pull and folder-watcher adapter selection, plus ASIAIR backward-compatible defaults."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from astropy.io import fits

from app.ecosystems import apply_smb_config, labels_for
from host.asiair.config import load_config
from host.asiair.names import ASIAIR_SHARES
from host.ingest.folder import FolderWatchSource
from host.ingest.names import is_light_ingest_path
from host.ingest.select import select_adapter, select_source
from host.ingest.xisf_convert import xisf_to_fits


class _Sink:
    def __init__(self) -> None:
        self.frames = []

    def accept(self, frame) -> None:
        self.frames.append(frame)

    def status(self):
        return None

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None


def test_adapter_selection_smb_and_folder():
    assert select_adapter(None) == "smb"
    assert select_adapter("asiair") == "smb"
    assert select_adapter("seestar") == "smb"
    assert select_adapter("seestar", "folder") == "folder"
    assert select_adapter("stellavita") == "smb"
    assert select_adapter("stellarmate") == "smb"
    assert select_adapter("nina") == "folder"
    assert select_adapter("sharpcap") == "folder"
    assert select_adapter("eagle") == "folder"
    assert select_adapter("nina", "smb") == "smb"
    assert labels_for("apt")["connect_short"] == "Watch APT Folder"


def test_asiair_config_stays_default_without_ecosystem_hints():
    cfg = load_config({})
    assert "share_names" not in cfg
    assert "mdns_names" not in cfg
    assert ASIAIR_SHARES == ["EMMC Images", "Udisk Images", "Images", "Samba"]
    hinted = load_config(apply_smb_config({}, "stellavita"))
    assert hinted["ecosystem"] == "stellavita"
    assert "StellaVita" in hinted["share_names"]
    assert "stellavita.local" in hinted["mdns_names"]
    seestar = load_config(apply_smb_config({}, "seestar"))
    assert seestar["ecosystem"] == "seestar"
    assert "EMMC Images" in seestar["share_names"]
    assert "MyWorks" in seestar["light_roots"]
    assert "seestar.local" in seestar["mdns_names"]


def test_select_source_keeps_asiair_puller_and_builds_folder_watcher(tmp_path: Path):
    from host.asiair.source import AsiairSourceImpl
    from host.platform.fake import FakePlatform

    asiair = select_source({}, FakePlatform(), tmp_path / "data", tmp_path / "root", ecosystem_id=None)
    assert isinstance(asiair, AsiairSourceImpl)
    asiair.stop()

    stellavita = select_source({}, FakePlatform(), tmp_path / "data2", tmp_path / "root2", ecosystem_id="stellavita")
    assert isinstance(stellavita, AsiairSourceImpl)
    assert stellavita._cfg["ecosystem"] == "stellavita"
    assert "StellaVita" in stellavita._cfg["share_names"]
    stellavita.stop()

    seestar = select_source({}, FakePlatform(), tmp_path / "data-seestar", tmp_path / "root-seestar", ecosystem_id="seestar")
    assert isinstance(seestar, AsiairSourceImpl)
    assert seestar._cfg["ecosystem"] == "seestar"
    assert "MyWorks" in seestar._cfg["light_roots"]
    seestar.stop()

    watched = tmp_path / "MyWorks"
    watched.mkdir()
    seestar_folder = select_source(
        {"folder_fallback": str(watched)},
        FakePlatform(),
        tmp_path / "data-seestar-folder",
        tmp_path / "root-seestar-folder",
        ecosystem_id="seestar",
    )
    assert isinstance(seestar_folder, FolderWatchSource)
    seestar_folder.stop()

    folder = tmp_path / "nina"
    folder.mkdir()
    watcher = select_source(
        {"folder_fallback": str(folder)},
        FakePlatform(),
        tmp_path / "data3",
        tmp_path / "root3",
        ecosystem_id="nina",
    )
    assert isinstance(watcher, FolderWatchSource)
    watcher.stop()


def _write_fits(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fits.PrimaryHDU(data=np.ones((4, 4), dtype=np.uint16)).writeto(path)


def test_folder_watcher_ingests_fits_and_xisf_and_skips_calibration(tmp_path: Path):
    capture = tmp_path / "capture"
    lights = capture / "LIGHT"
    _write_fits(lights / "M42_0001.fits")
    _write_fits(capture / "FLAT" / "flat_0001.fits")
    xisf_path = lights / "M42_0002.xisf"
    from xisf import XISF

    image = np.arange(16, dtype=np.uint16).reshape(4, 4)
    XISF.write(str(xisf_path), image[..., None])

    assert is_light_ingest_path("LIGHT/M42_0001.fits")
    assert is_light_ingest_path("LIGHT/M42_0002.xisf")
    assert not is_light_ingest_path("FLAT/flat_0001.fits")

    converted = tmp_path / "converted.fits"
    xisf_to_fits(xisf_path, converted)
    assert converted.is_file()

    sink = _Sink()
    watcher = FolderWatchSource(capture, tmp_path / "data", interval_s=0.2, device_name="N.I.N.A.")
    watcher._sink = sink
    pulled = watcher.scan_once()
    watcher.stop()
    names = sorted(frame.name for frame in sink.frames)
    assert pulled == 2
    assert names == ["M42_0001.fits", "M42_0002.xisf"]
    assert all(frame.frame_type == "light" for frame in sink.frames)
    assert (tmp_path / "data" / "spool" / "folder" / "M42_0002.fits").is_file()
