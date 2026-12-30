"""Packaging checks for the frames-and-star desktop and installer icons."""

from __future__ import annotations

import shutil
import struct
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MAC_DESKTOP = ROOT / "packaging" / "mac" / "desktop"
MAC_HOST = ROOT / "packaging" / "mac"

APP_ICO = HERE / "starparty_app.ico"
APP_PNG = HERE / "starparty_app_icon.png"
INSTALLER_ICO = HERE / "starparty_installer.ico"
INSTALLER_PNG = HERE / "starparty_installer_icon.png"
APP_ICNS = MAC_DESKTOP / "starparty_app.icns"
INSTALLER_ICNS = MAC_DESKTOP / "starparty_installer.icns"
MAC_APP_PNG = MAC_DESKTOP / "starparty_app_icon.png"
MAC_INSTALLER_PNG = MAC_DESKTOP / "starparty_installer_icon.png"
HOST_ICNS = MAC_HOST / "starparty_app.icns"

ICO_SIZES = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}
ICNS_TYPES = {
    "icp4",
    "icp5",
    "icp6",
    "ic07",
    "ic08",
    "ic09",
    "ic10",
    "ic11",
    "ic12",
    "ic13",
    "ic14",
}


def _ico_entries(path: Path) -> list[tuple[int, int]]:
    data = path.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert reserved == 0
    assert kind == 1
    assert count >= 1
    sizes = []
    for index in range(count):
        width, height, _colors, _reserved, _planes, bpp, nbytes, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + index * 16
        )
        assert bpp == 32
        assert nbytes > 0
        assert offset + nbytes <= len(data)
        sizes.append((width or 256, height or 256))
    return sizes


def _icns_types(path: Path) -> set[str]:
    data = path.read_bytes()
    assert data[:4] == b"icns"
    declared = struct.unpack(">I", data[4:8])[0]
    assert declared == len(data)
    types: set[str] = set()
    offset = 8
    while offset + 8 <= len(data):
        ostype = data[offset : offset + 4].decode("latin1")
        length = struct.unpack(">I", data[offset + 4 : offset + 8])[0]
        assert length >= 8
        types.add(ostype.strip())
        offset += length
    assert offset == len(data)
    return types


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert data[12:16] == b"IHDR"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def test_icon_files_exist_with_valid_headers() -> None:
    for path in (APP_ICO, INSTALLER_ICO):
        assert path.is_file(), path
        sizes = set(_ico_entries(path))
        assert ICO_SIZES <= sizes, (path, sizes)
    for path in (APP_ICNS, INSTALLER_ICNS, HOST_ICNS):
        assert path.is_file(), path
        types = _icns_types(path)
        assert ICNS_TYPES <= types, (path, types)
    for path in (APP_PNG, INSTALLER_PNG, MAC_APP_PNG, MAC_INSTALLER_PNG):
        assert path.is_file(), path
        assert _png_size(path) == (1024, 1024)
    assert APP_ICO.read_bytes() != INSTALLER_ICO.read_bytes()
    assert APP_ICNS.read_bytes() != INSTALLER_ICNS.read_bytes()
    assert APP_PNG.read_bytes() != INSTALLER_PNG.read_bytes()
    assert HOST_ICNS.read_bytes() == APP_ICNS.read_bytes()
    assert (HERE / "starparty.ico").read_bytes() == APP_ICO.read_bytes()
    assert (HERE / "starparty.png").read_bytes() == APP_PNG.read_bytes()
    assert (MAC_DESKTOP / "starparty.png").read_bytes() == MAC_APP_PNG.read_bytes()


def test_windows_desktop_and_installer_wire_the_upgraded_icons() -> None:
    installer = (HERE / "installer.nsi").read_text(encoding="utf-8")
    client = (HERE / "installer-client.nsi").read_text(encoding="utf-8")
    for text in (installer, client):
        assert 'Icon "starparty_installer.ico"' in text
        assert 'UninstallIcon "starparty_installer.ico"' in text
        assert '!define MUI_ICON "starparty_installer.ico"' in text
        assert '!define MUI_UNICON "starparty_installer.ico"' in text
        assert "starparty_app.ico" in text
        assert 'Icon "starparty.ico"' not in text
        assert "$INSTDIR\\starparty.ico" not in text
    build = (HERE / "build_installer.sh").read_text(encoding="utf-8")
    client_build = (HERE / "build_client.sh").read_text(encoding="utf-8")
    assert "desktop-splash" in build
    assert "desktop-splash" in client_build
    for text in (build, client_build):
        assert "starparty_app.ico" in text
        assert "starparty_app_icon.png" in text
        assert "starparty_installer.ico" in text
        assert "set_exe_icon.js" in text
        assert "starparty_app.ico" in text
        assert "--icon=starparty_app.ico" not in text
    for name in ("client-main.js", "main.js"):
        source = (HERE / name).read_text(encoding="utf-8")
        assert "starparty_app.ico" in source
        assert "starparty_app_icon.png" in source
        assert "starparty.ico" not in source
    shot = (HERE / "shot.js").read_text(encoding="utf-8")
    assert "starparty_app_icon.png" in shot


def test_macos_desktop_and_host_wire_the_upgraded_icons() -> None:
    plist = (MAC_DESKTOP / "info_plist.py").read_text(encoding="utf-8")
    assert 'CFBundleIconFile": "starparty_app.icns"' in plist
    build = (MAC_DESKTOP / "build_app.sh").read_text(encoding="utf-8")
    assert "starparty_app.icns" in build
    assert "starparty_installer.icns" in build
    assert '--icon="$APP_ICNS"' in build
    assert ".VolumeIcon.icns" in build
    host_plist = (MAC_HOST / "info_plist.py").read_text(encoding="utf-8")
    assert 'CFBundleIconFile": "starparty_app.icns"' in host_plist
    host_build = (MAC_HOST / "build_app.sh").read_text(encoding="utf-8")
    assert "starparty_app.icns" in host_build


def test_icon_pack_zip_is_not_committed() -> None:
    tracked = list(ROOT.rglob("starparty_frames_star_icons*.zip"))
    assert tracked == []
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "*.zip" in gitignore
    mac_ignore = (MAC_DESKTOP / ".gitignore").read_text(encoding="utf-8")
    assert "starparty_app.icns" not in mac_ignore
    assert "starparty_installer.icns" not in mac_ignore


def _pe_group_icon_sizes(path: Path) -> list[tuple[int, int]]:
    data = path.read_bytes()
    assert data[:2] == b"MZ"
    e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]
    coff = e_lfanew + 4
    num_sections = struct.unpack_from("<H", data, coff + 2)[0]
    opt_size = struct.unpack_from("<H", data, coff + 16)[0]
    opt = coff + 20
    magic = struct.unpack_from("<H", data, opt)[0]
    dd = opt + (96 if magic == 0x10B else 112)
    rsrc_rva = struct.unpack_from("<I", data, dd + 16)[0]
    sec_off = opt + opt_size
    sections = []
    for index in range(num_sections):
        off = sec_off + index * 40
        vsize = struct.unpack_from("<I", data, off + 8)[0]
        vaddr = struct.unpack_from("<I", data, off + 12)[0]
        rawsize = struct.unpack_from("<I", data, off + 16)[0]
        rawptr = struct.unpack_from("<I", data, off + 20)[0]
        sections.append((vaddr, vsize, rawptr, rawsize))

    def rva_to_off(rva: int) -> int:
        for vaddr, vsize, rawptr, rawsize in sections:
            if vaddr <= rva < vaddr + max(vsize, rawsize):
                return rawptr + (rva - vaddr)
        raise AssertionError(hex(rva))

    def parse_dir(offset: int) -> list[tuple[int, int]]:
        named, ids = struct.unpack_from("<HH", data, offset + 12)
        return [struct.unpack_from("<II", data, offset + 16 + i * 8) for i in range(named + ids)]

    base = rva_to_off(rsrc_rva)
    for name, value in parse_dir(base):
        if (name & 0xFFFF) != 14 or not (value & 0x80000000):
            continue
        for _name2, value2 in parse_dir(base + (value & 0x7FFFFFFF)):
            if not (value2 & 0x80000000):
                continue
            for _name3, value3 in parse_dir(base + (value2 & 0x7FFFFFFF)):
                if value3 & 0x80000000:
                    continue
                rva, size, *_rest = struct.unpack_from("<IIII", data, base + value3)
                blob = data[rva_to_off(rva) : rva_to_off(rva) + size]
                count = struct.unpack_from("<H", blob, 4)[0]
                return [((blob[6 + i * 14] or 256), (blob[7 + i * 14] or 256)) for i in range(count)]
    raise AssertionError(f"no group icon in {path}")


def test_nsis_installer_embeds_the_installer_icon(tmp_path: Path) -> None:
    makensis = shutil.which("makensis")
    if not makensis:
        pytest.skip("makensis is not installed")
    stub = tmp_path / "win-unpacked"
    stub.mkdir()
    (stub / "StarParty.exe").write_bytes(b"stub")
    (stub / "starparty_app.ico").write_bytes(APP_ICO.read_bytes())
    (tmp_path / "installer.nsi").write_text((HERE / "installer.nsi").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "starparty_installer.ico").write_bytes(INSTALLER_ICO.read_bytes())
    subprocess.run([makensis, "installer.nsi"], cwd=tmp_path, check=True, capture_output=True)
    setup = tmp_path / "StarPartySetup.exe"
    assert setup.is_file()
    sizes = set(_pe_group_icon_sizes(setup))
    assert ICO_SIZES <= sizes, sizes


def test_set_exe_icon_embeds_the_app_icon(tmp_path: Path) -> None:
    node = shutil.which("node")
    makensis = shutil.which("makensis")
    if not node or not makensis:
        pytest.skip("node and makensis are required")
    stub = tmp_path / "win-unpacked"
    stub.mkdir()
    (stub / "StarParty.exe").write_bytes(b"stub")
    (tmp_path / "installer.nsi").write_text((HERE / "installer.nsi").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "starparty_installer.ico").write_bytes(INSTALLER_ICO.read_bytes())
    subprocess.run([makensis, "installer.nsi"], cwd=tmp_path, check=True, capture_output=True)
    setup = tmp_path / "StarPartySetup.exe"
    subprocess.run(
        [node, str(HERE / "set_exe_icon.js"), str(setup), str(APP_ICO)],
        check=True,
        capture_output=True,
        cwd=HERE,
    )
    sizes = set(_pe_group_icon_sizes(setup))
    assert ICO_SIZES <= sizes, sizes
