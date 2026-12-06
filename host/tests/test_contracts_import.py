"""The contract modules import, and the port rule is recorded next to API_VERSION."""

from host.contracts import API_VERSION
from host.contracts.asiair import AsiairSource, AsiairStatus
from host.contracts.network import LanInfo, NetworkManager, TunnelInfo
from host.contracts.platform import PLATFORM_API_VERSION, DownloadSpec, LanAddress, Platform
from host.contracts.types import FrameSink, PulledFrame, SinkRejected, SinkRetryable, SinkStatus
from host.contracts.uploader import UploadTarget, Uploader


def test_contracts_import():
    assert API_VERSION == 1
    assert PLATFORM_API_VERSION == 1
    assert AsiairStatus().state == "idle"
    assert LanInfo().enabled is False
    assert TunnelInfo().state == "off"
    frame = PulledFrame(
        local_path=__import__("pathlib").Path("x.fits"),
        name="x.fits",
        size=1,
        sha256="a" * 64,
        frame_type="light",
        remote_key="EMMC Images/x.fits",
        mtime=0.0,
    )
    assert frame.rig == "default"
    err = SinkRetryable("later", retry_after_s=1.5)
    assert err.retry_after_s == 1.5
    assert issubclass(SinkRejected, Exception)
    assert SinkStatus().uploaded == 0
    target = UploadTarget(base_url="http://127.0.0.1:9", invite_token="spi_" + "a" * 32)
    assert target.invite_token.startswith("spi_")
    spec = DownloadSpec(url="https://example.invalid/c", sha256="", archive="none", member=None, filename="c")
    assert spec.archive == "none"
    for protocol in (FrameSink, AsiairSource, NetworkManager, Uploader, Platform):
        assert getattr(protocol, "_is_protocol", False) or hasattr(protocol, "__protocol_attrs__")
    address = LanAddress(ip="192.168.1.50", iface="fake0", netmask="255.255.255.0", is_private=True)
    assert address.is_private
