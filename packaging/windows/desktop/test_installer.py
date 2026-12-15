"""Run pytest test_installer.py under Wine with an X display after building Test.

To use 64-bit Wine alone, build with makensis -X"Target amd64-unicode"
-DSTARPARTY_TEST=1 installer.nsi. STARPARTY_TEST_INSTALLER selects another build.
"""

import os
import shutil
import subprocess
from pathlib import Path, PureWindowsPath


def test_fresh_test_installs_and_directory_guards(tmp_path):
    default_setup = Path(__file__).with_name("StarPartySetup-Test.exe")
    setup = Path(os.environ.get("STARPARTY_TEST_INSTALLER", default_setup)).resolve(strict=True)
    prefix = tmp_path / "wine"
    env = dict(
        os.environ,
        WINEPREFIX=str(prefix),
        HOME=str(tmp_path),
        WINEDLLOVERRIDES="mscoree,mshtml=",
        WINEDEBUG="-all",
    )

    def run(*args, expected=0):
        result = subprocess.run(["wine", *args], env=env, timeout=180)
        assert result.returncode == expected, (args, result.returncode)

    def installed(target):
        for name in ("StarParty.exe", "starparty.test", "Uninstall.exe"):
            assert (target / name).is_file()

    try:
        run("wineboot", "-i")
        drive = prefix / "drive_c"
        local = next((drive / "users").glob("*/AppData/Local"))
        default = local / "StarPartyTest"
        real = local / "StarParty"
        assert not real.exists()
        run(setup, "/S", "/D=" + str_windows(real, drive), expected=2)
        assert not real.exists()
        assert not default.exists()
        run(setup, "/S")
        installed(default)

        # Run the uninstaller in place so its exit code reflects un.onInit.
        uninstall = default / "Uninstall.exe"
        real.mkdir()
        sentinel = real / "keep.txt"
        sentinel.write_text("keep")
        run(uninstall, "/S", "_?=" + str_windows(real, drive), expected=2)
        assert sentinel.read_text() == "keep"
        assert uninstall.exists()
        run(uninstall, "/S", "_?=" + str_windows(default, drive))
        assert not (default / "StarParty.exe").exists()

        for index, suffix in enumerate(("StarParty", "NotTest", "StarPartyTestX", r"StarPartyTest\sub")):
            parent = drive / f"rejected{index}"
            run(setup, "/S", f"/D=C:\\{parent.name}\\{suffix}", expected=2)
            assert not parent.exists()

        for index, suffix in enumerate(("StarPartyTest", "sTaRpArTyTeSt\\\\")):
            target = drive / f"fresh{index}" / suffix.rstrip("\\")
            assert not target.parent.exists()
            run(setup, "/S", f"/D=C:\\fresh{index}\\{suffix}")
            installed(target)
            run(target / "Uninstall.exe", "/S", "_?=" + str_windows(target, drive))
            assert not (target / "StarParty.exe").exists()
        assert sentinel.read_text() == "keep"
    finally:
        subprocess.run(["wineserver", "-k"], env=env, timeout=30)
        subprocess.run(["wineserver", "-w"], env=env, timeout=30, check=True)
        if prefix.exists():
            shutil.rmtree(prefix)


def str_windows(path, drive):
    return str(PureWindowsPath("C:/", path.relative_to(drive)))
