"""macOS /Volumes and SMB listing helpers. Uses a temp tree, never a real share."""

from __future__ import annotations

from pathlib import Path

from host.platform.macos_volumes import (
    asiair_folder_candidates,
    list_mounted_volumes,
    parse_mount_table,
    parse_smbutil_shares,
)


MOUNT = """
/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)
/dev/disk4s1 on /Volumes/ASIAIR (exfat, local, nodev, nosuid, noowners)
//guest@asiair._smb._tcp.local/EMMC%20Images on /Volumes/EMMC Images (smbfs, nodev, nosuid, mounted by justin)
//guest@nas._smb._tcp.local/Public on /Volumes/Public (smbfs, nodev, nosuid)
"""

SMBUTIL = """
Share                                           Type    Comments
-------------------------------
EMMC Images                                     Disk
Udisk Images                                    Disk
IPC$                                            Pipe
2 shares listed
"""


def test_parse_mount_table_marks_smb_and_usb() -> None:
    rows = parse_mount_table(MOUNT)
    by_mount = {row["mount"]: row for row in rows}
    assert by_mount["/Volumes/ASIAIR"]["smb"] is False
    assert by_mount["/Volumes/EMMC Images"]["smb"] is True
    assert by_mount["/Volumes/EMMC Images"]["fstype"] == "smbfs"
    assert by_mount["/"]["fstype"] == "apfs"


def test_parse_smbutil_shares_skips_ipc() -> None:
    assert parse_smbutil_shares(SMBUTIL) == ["EMMC Images", "Udisk Images"]


def test_volumes_discovers_asiair_usb_and_fits_folder(tmp_path: Path) -> None:
    asiair = tmp_path / "ASIAIR"
    (asiair / "Autorun" / "Light" / "M31").mkdir(parents=True)
    (asiair / "Autorun" / "Light" / "M31" / "Light_1.fit").write_bytes(b"SIMPLE  =")
    other = tmp_path / "Vacation"
    other.mkdir()
    (other / "notes.txt").write_text("no frames", encoding="utf-8")
    fits = tmp_path / "Night"
    fits.mkdir()
    (fits / "frame.fits").write_bytes(b"SIMPLE  =")
    rows = {row["name"]: row for row in list_mounted_volumes(tmp_path)}
    assert rows["ASIAIR"]["asiair"] is True
    assert rows["Vacation"]["fits"] is False
    assert rows["Night"]["fits"] is True
    found = asiair_folder_candidates(tmp_path)
    assert str(asiair) in found
    assert str(fits) in found
    assert str(other) not in found
