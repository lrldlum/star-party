"""Packaging checks that run on Linux: plist, pins, smoke flow, signing redaction, no system changes."""

from __future__ import annotations

import io
import os
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

import ci_smoke_server
import entry
import fetch_cloudflared
import info_plist
import smoke_test
from host.platform.macos import FIREWALL_HINT, LOCAL_NETWORK_HINT, DownloadSpec

ROOT = Path(__file__).resolve().parents[3]
MAC = Path(__file__).resolve().parents[1]

SECRET_VALUE_NAMES = (
    "MACOS_CERT_P12_BASE64",
    "MACOS_CERT_PASSWORD",
    "ASC_KEY_ID",
    "ASC_ISSUER_ID",
    "ASC_KEY_P8_BASE64",
    "APPLE_TEAM_ID",
    "p12_password",
    "p12_b64",
    "p8_b64",
    "key_id",
    "issuer_id",
    "team_id",
    "KC_PASS",
    "IDENTITY",
)

DANGEROUS = (
    "socketfilterfw",
    "pfctl",
    "launchctl load",
    "launchctl bootstrap",
    "defaults write",
    "spctl --add",
    "sudo",
    "APPLE_ID",
    "APPLE_APP_PASSWORD",
    "APPLE_CERT_P12_BASE64",
    "APPLE_CERT_PASSWORD",
    "--apple-id",
)


def test_info_plist_has_only_the_local_network_privacy_keys() -> None:
    plist = info_plist.info_plist("0.1.0", "7")
    info_plist.assert_plist(plist)
    assert plist["LSUIElement"] is True
    assert plist["LSMinimumSystemVersion"] == "14.0"
    assert plist["NSLocalNetworkUsageDescription"] == LOCAL_NETWORK_HINT
    assert plist["NSBonjourServices"] == ["_smb._tcp"]
    assert info_plist.unexpected_privacy_keys(plist) == []
    assert "NSCameraUsageDescription" not in plist
    assert "NSLocationUsageDescription" not in plist


def test_readme_covers_the_mac_notes() -> None:
    text = (MAC / "README.md").read_text(encoding="utf-8")
    assert FIREWALL_HINT in text
    assert LOCAL_NETWORK_HINT in text
    for phrase in (
        "Open Anyway",
        "macOS 15",
        "Control-click",
        'xattr -dr com.apple.quarantine "Star Party Host.app"',
        "caffeinate",
        "lid",
        "Library/Application Support/StarPartyHost",
        "16 GB",
        "one stack at a time",
        "hotspot",
        "bridge",
        "Venue Wi-Fi",
        "Developer ID",
        "App Store Connect API",
        "not use an Apple ID",
        "app-specific password",
        "TestFlight",
        "Mac App Store",
        "POLAROY TECHNOLOGIES LLC",
        "Account Holder",
        "Developer role",
        "set-mac-signing-secrets.sh",
        "Keychain Access",
        "Manage Certificates",
        "downloaded once",
        "MACOS_CERT_P12_BASE64",
        "MACOS_CERT_PASSWORD",
        "ASC_KEY_ID",
        "ASC_ISSUER_ID",
        "ASC_KEY_P8_BASE64",
        "APPLE_TEAM_ID",
        "brew install gh",
        "gh auth login",
    ):
        assert phrase in text, phrase


def test_pins_match_backend_and_skip_server_deps() -> None:
    backend = (ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8")
    mac_lines = [
        line.strip()
        for line in (MAC / "requirements-mac.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    for line in ("numpy==2.1.3", "scipy==1.18.1", "astropy==8.0.2", "sep==1.4.1", "pillow==13.0.0"):
        assert line in backend
        assert line in mac_lines
    for banned in ("psycopg", "boto3", "cupy"):
        assert all(banned not in line for line in mac_lines)


def test_requirements_pin_mlx() -> None:
    text = (MAC / "requirements-mac.txt").read_text(encoding="utf-8")
    assert "mlx==0.32.5" in text
    assert "mlx-metal==0.32.5" in text
    spec = (MAC / "StarPartyHost.spec").read_text(encoding="utf-8")
    assert "mlx.metallib" in spec
    assert "libmlx.dylib" in spec
    assert (MAC / "hooks" / "hook-astropy.py").is_file()


def test_product_scripts_make_no_system_changes() -> None:
    files = [
        ROOT / "host" / "platform" / "macos.py",
        MAC / "entry.py",
        MAC / "ci_smoke_server.py",
        MAC / "build_app.sh",
        MAC / "setup.command",
        MAC / "start_host.command",
        MAC / "start_uploader.command",
        MAC / "stop_host.command",
        MAC / "sign_and_notarize.sh",
        MAC / "set-mac-signing-secrets.sh",
        MAC / "fetch_cloudflared.py",
        MAC / "StarPartyHost.spec",
    ]
    for path in files:
        text = path.read_text(encoding="utf-8")
        for needle in DANGEROUS:
            assert needle not in text, f"{path.name} contains {needle}"
    workflow = (ROOT / ".github" / "workflows" / "mac.yml").read_text(encoding="utf-8")
    for needle in (
        "pfctl",
        "launchctl load",
        "launchctl bootstrap",
        "defaults write",
        "spctl --add",
        "sudo",
        "APPLE_ID",
        "APPLE_APP_PASSWORD",
        "--apple-id",
        "--password",
    ):
        assert needle not in workflow, needle
    assert "socketfilterfw --listapps" in workflow
    assert "notarytool submit" in workflow
    assert "--key" in (MAC / "sign_and_notarize.sh").read_text(encoding="utf-8")


def test_shell_scripts_do_not_echo_secret_values() -> None:
    for name in ("sign_and_notarize.sh", "set-mac-signing-secrets.sh", "build_app.sh"):
        text = (MAC / name).read_text(encoding="utf-8")
        assert "set -x" not in text
        assert "set +x" in text
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            prints = "echo" in stripped or (stripped.startswith("printf") and "|" not in stripped)
            if not prints:
                continue
            for secret in SECRET_VALUE_NAMES:
                assert f"${secret}" not in stripped, f"{name}: {stripped}"
                assert f"${{{secret}" not in stripped, f"{name}: {stripped}"


def test_sign_dry_run_redacts_values(tmp_path: Path) -> None:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ["HOME"],
        "SIGN_DRY_RUN": "1",
        "MACOS_CERT_P12_BASE64": "dryrun-p12-value-zz",
        "MACOS_CERT_PASSWORD": "dryrun-password-zz",
        "ASC_KEY_ID": "dryrun-key-zz",
        "ASC_ISSUER_ID": "dryrun-issuer-zz",
        "ASC_KEY_P8_BASE64": "dryrun-p8-zz",
        "APPLE_TEAM_ID": "dryrun-team-zz",
    }
    proc = subprocess.run(
        ["bash", str(MAC / "sign_and_notarize.sh"), str(tmp_path / "App.app"), str(tmp_path / "out.zip")],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    output = proc.stdout + proc.stderr
    assert "codesign --force --options runtime --timestamp --entitlements" in proc.stdout
    assert "xcrun notarytool submit" in proc.stdout
    assert "--key <redacted.p8>" in proc.stdout
    assert "--key-id <redacted>" in proc.stdout
    assert "--issuer <redacted>" in proc.stdout
    assert "--wait" in proc.stdout
    assert "spctl --assess --type execute -vv" in proc.stdout
    assert "ditto -c -k --keepParent" in proc.stdout
    for secret in ("dryrun-p12-value-zz", "dryrun-password-zz", "dryrun-key-zz", "dryrun-issuer-zz", "dryrun-p8-zz", "dryrun-team-zz"):
        assert secret not in output


def test_sign_skips_when_secrets_are_absent(tmp_path: Path) -> None:
    env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]}
    proc = subprocess.run(
        ["bash", str(MAC / "sign_and_notarize.sh"), str(tmp_path / "missing.app"), str(tmp_path / "out.zip")],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Signing skipped: no Apple secrets configured (alpha is unsigned)" in proc.stdout
    for name in SECRET_VALUE_NAMES[:6]:
        assert name in proc.stdout


def test_set_secrets_requires_gh(tmp_path: Path) -> None:
    proc = subprocess.run(
        ["bash", str(MAC / "set-mac-signing-secrets.sh")],
        check=False,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
    )
    assert proc.returncode != 0
    assert "brew install gh" in proc.stdout
    assert "gh auth login" in proc.stdout


def test_set_secrets_requires_auth(tmp_path: Path) -> None:
    fake = tmp_path / "gh"
    fake.write_text("#!/bin/bash\nexit 1\n", encoding="utf-8")
    fake.chmod(0o755)
    proc = subprocess.run(
        ["bash", str(MAC / "set-mac-signing-secrets.sh")],
        check=False,
        capture_output=True,
        text=True,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path)},
    )
    assert proc.returncode != 0
    assert "brew install gh" in proc.stdout
    assert "gh auth login" in proc.stdout


def test_set_secrets_prints_names_only(tmp_path: Path) -> None:
    store = tmp_path / "store"
    store.mkdir()
    fake = tmp_path / "gh"
    fake.write_text(
        "#!/bin/bash\n"
        'if [ "$1" = "auth" ]; then exit 0; fi\n'
        'name="$3"\n'
        'cat > "$GH_FAKE_DIR/$name.body"\n'
        'printf "%s\\n" "$@" > "$GH_FAKE_DIR/$name.args"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    p12 = tmp_path / "cert.p12"
    p8 = tmp_path / "AuthKey.p8"
    p12.write_bytes(b"not-a-real-certificate")
    p8.write_bytes(b"not-a-real-api-key")
    password = "test-password-not-real"
    key_id = "ABCDE12345"
    issuer = "00000000-0000-0000-0000-000000000000"
    team = "TEAMID1234"
    answers = "\n".join([str(p12), password, str(p8), key_id, issuer, team]) + "\n"
    proc = subprocess.run(
        ["bash", str(MAC / "set-mac-signing-secrets.sh")],
        check=False,
        capture_output=True,
        text=True,
        input=answers,
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "GH_FAKE_DIR": str(store),
        },
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines() == [
        "MACOS_CERT_P12_BASE64",
        "MACOS_CERT_PASSWORD",
        "ASC_KEY_ID",
        "ASC_ISSUER_ID",
        "ASC_KEY_P8_BASE64",
        "APPLE_TEAM_ID",
    ]
    combined = proc.stdout + proc.stderr
    for secret in (password, key_id, issuer, team, "not-a-real-certificate", "not-a-real-api-key"):
        assert secret not in combined
    import base64

    assert base64.b64decode((store / "MACOS_CERT_P12_BASE64.body").read_text(encoding="utf-8")) == p12.read_bytes()
    assert (store / "MACOS_CERT_PASSWORD.body").read_text(encoding="utf-8") == password
    assert (store / "ASC_KEY_ID.body").read_text(encoding="utf-8") == key_id
    assert (store / "ASC_KEY_P8_BASE64.body").read_text(encoding="utf-8")
    args = (store / "APPLE_TEAM_ID.args").read_text(encoding="utf-8").splitlines()
    assert args[:5] == ["secret", "set", "APPLE_TEAM_ID", "-R", "lrldlum/star-party"]
    assert team not in proc.stdout


def test_set_secrets_hides_a_rejected_team_id(tmp_path: Path) -> None:
    fake = tmp_path / "gh"
    fake.write_text("#!/bin/bash\nexit 0\n", encoding="utf-8")
    fake.chmod(0o755)
    p12 = tmp_path / "cert.p12"
    p8 = tmp_path / "AuthKey.p8"
    p12.write_bytes(b"x")
    p8.write_bytes(b"y")
    bad_team = "nope"
    answers = "\n".join([str(p12), "pw", str(p8), "ABCDE12345", "00000000-0000-0000-0000-000000000000", bad_team]) + "\n"
    proc = subprocess.run(
        ["bash", str(MAC / "set-mac-signing-secrets.sh")],
        check=False,
        capture_output=True,
        text=True,
        input=answers,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path)},
    )
    assert proc.returncode != 0
    assert bad_team not in proc.stdout + proc.stderr
    assert "Team ID must be 10 letters or digits." in proc.stderr


def test_fetch_finds_host_without_pythonpath() -> None:
    """The build runs fetch_cloudflared.py before PYTHONPATH is set. CI failed with
    ModuleNotFoundError: No module named 'host' when the script looked one directory too high."""
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys\n"
            "from pathlib import Path\n"
            "sys.path = [p for p in sys.path if Path(p).name != '' ]\n"
            "import importlib.util\n"
            f"path = Path({str(MAC / 'fetch_cloudflared.py')!r})\n"
            "spec = importlib.util.spec_from_file_location('fetch_cloudflared_boot', path)\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "mod._ensure_import_path()\n"
            "import host.platform.macos as macos\n"
            "assert macos.CLOUDFLARED_SHA256\n",
        ],
        check=False,
        capture_output=True,
        text=True,
        env={"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", ""), "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert proc.returncode == 0, proc.stderr


def test_extract_refuses_extra_members_and_checks_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    good = tmp_path / "good.tgz"
    with tarfile.open(good, "w:gz") as bundle:
        payload = b"#!/bin/sh\necho cloudflared\n"
        info = tarfile.TarInfo("cloudflared")
        info.size = len(payload)
        info.mode = 0o755
        bundle.addfile(info, io.BytesIO(payload))
    dest = tmp_path / "out" / "cloudflared"
    fetch_cloudflared.extract_member(good, "cloudflared", dest)
    assert dest.read_bytes() == b"#!/bin/sh\necho cloudflared\n"
    assert dest.stat().st_mode & stat.S_IXUSR

    extra = tmp_path / "extra.tgz"
    with tarfile.open(extra, "w:gz") as bundle:
        info = tarfile.TarInfo("cloudflared")
        info.size = 1
        bundle.addfile(info, io.BytesIO(b"z"))
        info = tarfile.TarInfo("other")
        info.size = 1
        bundle.addfile(info, io.BytesIO(b"q"))
    with pytest.raises(RuntimeError):
        fetch_cloudflared.extract_member(extra, "cloudflared", tmp_path / "nope")

    class _Resp(io.BytesIO):
        def __enter__(self) -> "_Resp":
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

    monkeypatch.setattr(fetch_cloudflared.urllib.request, "urlopen", lambda *_a, **_k: _Resp(b"abc"))
    spec = DownloadSpec(
        url="https://example.invalid/cloudflared-darwin-arm64.tgz",
        sha256="0" * 64,
        archive="tgz",
        member="cloudflared",
        filename="cloudflared-darwin-arm64.tgz",
    )
    archive = tmp_path / "bad.tgz"
    fetch_cloudflared.download(spec, archive)
    assert archive.read_bytes() == b"abc"
    binary = tmp_path / "cloudflared"
    binary.write_bytes(b"not-the-pinned-binary")
    with pytest.raises(fetch_cloudflared.HashMismatch):
        fetch_cloudflared.verify_sha256(binary, spec.sha256)
    assert not binary.exists()


def test_auto_probe_falls_back_without_raising() -> None:
    from metal_probe import classify_probe, probe_auto, probe_log_line

    assert classify_probe(False, False, False, "ImportError") == ("cpu", "MLX not available (ImportError)")
    assert classify_probe(True, False, False, "") == ("cpu", "metal unavailable, CPU")
    assert classify_probe(True, True, False, "RuntimeError") == ("cpu", "metal unavailable, CPU")
    assert classify_probe(True, True, True, "") == ("metal", "ok")
    result = probe_auto()
    line = probe_log_line(result)
    assert "Traceback" not in line
    if not result["mlx_imported"]:
        assert result["active"] == "cpu"
        assert str(result["reason"]).startswith("MLX not available")
        assert "mlx_imported=no" in line
    elif result["metal_available"]:
        assert result["active"] == "metal"
        assert result["reason"] == "ok"
    else:
        assert result["active"] == "cpu"
        assert result["reason"] == "metal unavailable, CPU"


def test_host_test_packages_have_init() -> None:
    root = ROOT / "host"
    missing = []
    for conftest in root.rglob("conftest.py"):
        if not (conftest.parent / "__init__.py").is_file():
            missing.append(str(conftest.parent.relative_to(ROOT)))
    assert missing == []


def test_prune_drops_tests_cuda_and_static_libs(tmp_path: Path) -> None:
    from prune_app import duplicate_libraries, prune, should_drop

    app = tmp_path / "Star Party Host.app"
    (app / "Contents" / "Frameworks" / "scipy" / "tests").mkdir(parents=True)
    (app / "Contents" / "Frameworks" / "numpy" / "tests").mkdir(parents=True)
    (app / "Contents" / "Frameworks" / "torch").mkdir(parents=True)
    (app / "Contents" / "Frameworks" / "nvidia" / "cublas").mkdir(parents=True)
    (app / "Contents" / "Frameworks").mkdir(parents=True, exist_ok=True)
    payload = b"same-dylib"
    # The metallib starts next to the data copy, not next to libmlx.dylib.
    metal_extra = app / "Contents" / "Resources" / "mlx" / "mlx.metallib"
    metal_keep = app / "Contents" / "Frameworks" / "mlx" / "lib" / "mlx.metallib"
    metal_extra.parent.mkdir(parents=True, exist_ok=True)
    metal_keep.parent.mkdir(parents=True, exist_ok=True)
    metal_extra.write_bytes(b"metal" * 10)
    (metal_keep.parent / "libmlx.dylib").write_bytes(b"dylib")
    runner = app / "Contents" / "Frameworks" / "astropy" / "tests" / "runner.py"
    runner.parent.mkdir(parents=True, exist_ok=True)
    runner.write_bytes(b"runner")
    (app / "Contents" / "Frameworks" / "astropy" / "tests" / "test_logger.py").write_bytes(b"t")
    fits_test = app / "Contents" / "Frameworks" / "astropy" / "io" / "fits" / "tests" / "data.fits"
    fits_test.parent.mkdir(parents=True, exist_ok=True)
    fits_test.write_bytes(b"fits")
    (app / "Contents" / "Frameworks" / "scipy" / "tests" / "data.npy").write_bytes(b"t" * 10)
    (app / "Contents" / "Frameworks" / "numpy" / "tests" / "test_umath.py").write_bytes(b"t")
    (app / "Contents" / "Frameworks" / "torch" / "libtorch.dylib").write_bytes(b"torch")
    (app / "Contents" / "Frameworks" / "nvidia" / "cublas" / "libcublas.dylib").write_bytes(b"nv")
    (app / "Contents" / "Frameworks" / "libfoo.a").write_bytes(b"static")
    (app / "Contents" / "Resources" / "bin").mkdir(parents=True)
    (app / "Contents" / "Resources" / "bin" / "cloudflared").write_bytes(payload)
    assert should_drop(Path("Contents/Frameworks/scipy/tests/data.npy"))
    assert should_drop(Path("Contents/Frameworks/libfoo.a"))
    assert should_drop(Path("Contents/Frameworks/astropy/io/fits/tests/data.fits"))
    assert not should_drop(Path("Contents/Frameworks/astropy/tests/runner.py"))
    assert should_drop(Path("Contents/Frameworks/astropy/tests/test_logger.py"))
    assert not should_drop(Path("Contents/Frameworks/libmlx.dylib"))
    assert not should_drop(Path("Contents/Resources/bin/cloudflared"))
    removed_files, removed_bytes = prune(app)
    assert removed_files >= 5
    assert removed_bytes > 0
    assert metal_keep.is_file()
    assert metal_keep.read_bytes() == b"metal" * 10
    assert not metal_extra.exists()
    assert runner.is_file()
    assert not fits_test.exists()
    assert (app / "Contents" / "Resources" / "bin" / "cloudflared").is_file()
    assert not (app / "Contents" / "Frameworks" / "torch").exists()
    assert duplicate_libraries(app) == []


def test_build_info_mac_signing_unsigned_and_notarized(tmp_path: Path) -> None:
    from build_info import main, read_build_info, set_mac_signing, write_build_info

    path = tmp_path / "Contents" / "Resources" / "build_info.json"
    assert main([
        "--write", str(path),
        "--mac-signing", "unsigned",
        "--version", "0.1.0",
        "--git", "abc123",
        "--arch", "arm64",
    ]) == 0
    write_build_info(path, mac_signing="unsigned", version="0.1.0", git="abc123", arch="arm64")
    unsigned = read_build_info(path)
    assert unsigned["mac_signing"] == "unsigned"
    assert unsigned["version"] == "0.1.0"
    assert unsigned["git"] == "abc123"
    assert main(["--set", "notarized", str(path)]) == 0
    set_mac_signing(path, "notarized")
    notarized = read_build_info(path)
    assert notarized["mac_signing"] == "notarized"
    assert notarized["version"] == "0.1.0"
    assert notarized["git"] == "abc123"
    with pytest.raises(ValueError):
        set_mac_signing(path, "signed")
    with pytest.raises(ValueError):
        write_build_info(tmp_path / "other.json", mac_signing="skipped", version="0", git="x")


def test_build_and_sign_scripts_record_both_mac_signing_modes() -> None:
    build = (MAC / "build_app.sh").read_text(encoding="utf-8")
    sign = (MAC / "sign_and_notarize.sh").read_text(encoding="utf-8")
    assert "build_info.py" in build
    assert "--mac-signing unsigned" in build
    assert "Contents/Resources/build_info.json" in build
    assert "$STAGE/build_info.json" in build
    skip_at = sign.index("Signing skipped:")
    notarized_at = sign.index("--set notarized")
    seal_at = sign.index("sign_macho \"$APP\"")
    assert "build_info.py" not in sign[: sign.index("if [ \"${SIGN_DRY_RUN:-}\" = \"1\" ]; then")]
    assert skip_at < notarized_at < seal_at


def test_host_conftest_installs_fcntl_before_platform() -> None:
    """The package conftest loads host.platform before its own body runs."""
    script = r"""
import sys

class Block:
    def find_spec(self, name, path=None, target=None):
        if name == "fcntl":
            raise ModuleNotFoundError(name)
        return None

sys.meta_path.insert(0, Block())
sys.modules.pop("fcntl", None)
import host.conftest
import host.platform
assert hasattr(sys.modules["fcntl"], "flock")
print("ok")
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    assert completed.returncode == 0, completed.stderr
    assert "ok" in completed.stdout


def test_mlx_load_path_points_at_the_shipped_library() -> None:
    from fix_mlx_links import replacement

    assert replacement("@rpath/libmlx.dylib", set(), {"libmlx.dylib"}) == "@loader_path/lib/libmlx.dylib"
    assert replacement("@rpath/libjaccl.dylib", {"libjaccl.dylib"}, set()) == "@loader_path/libjaccl.dylib"
    assert replacement("/usr/lib/libSystem.B.dylib", {"libmlx.dylib"}, {"libmlx.dylib"}) is None
    assert replacement("@rpath/libmlx.dylib", set(), set()) is None


def test_mac_defaults_to_auto_and_signs_metallib() -> None:
    assert 'setdefault("STACK_BACKEND", "auto")' in (MAC / "entry.py").read_text(encoding="utf-8")
    assert "STACK_BACKEND:-auto" in (MAC / "start_host.command").read_text(encoding="utf-8")
    assert "-ef" in (MAC / "build_app.sh").read_text(encoding="utf-8")
    sign = (MAC / "sign_and_notarize.sh").read_text(encoding="utf-8")
    assert "*.metallib" in sign
    assert "sign_metallib" in sign
    assert "sort -nr" in sign


def test_choose_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STARPARTY_CI_SMOKE", "1")
    assert entry.choose_mode() == "ci-smoke"
    monkeypatch.delenv("STARPARTY_CI_SMOKE", raising=False)
    if entry._core_available():
        assert entry.choose_mode() == "core"
    else:
        assert entry.choose_mode() == "missing-core"


def test_normal_launch_calls_core_when_present(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STARPARTY_HOME", str(tmp_path))
    monkeypatch.delenv("STARPARTY_CI_SMOKE", raising=False)
    if not entry._core_available():
        with pytest.raises(SystemExit) as caught:
            entry.main()
        assert caught.value.code == 1
        assert "host.core is not in this build" in (tmp_path / "logs" / "host.log").read_text(encoding="utf-8")
        assert not (tmp_path / "host.pid").exists()
        return
    import host.core.run as core_run

    called: dict[str, bool] = {}

    def fake_main(argv: list[str] | None = None) -> int:
        called["yes"] = True
        return 0

    monkeypatch.setattr(core_run, "main", fake_main)
    assert entry.main() is None or called["yes"]
    assert called["yes"] is True
    assert not (tmp_path / "host.pid").exists()


def test_smoke_flow_against_stand_in(tmp_path: Path) -> None:
    def fake_stack(paths: list[Path], dest: Path) -> str:
        assert len(paths) >= 1
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"\xff\xd8\xff\xd9")
        return "fake"

    url, stop = ci_smoke_server.serve_in_thread(tmp_path, stacker=fake_stack, port=0)
    try:
        smoke_test.run_smoke_flow(url, tmp_path)
    finally:
        stop()
    log = (tmp_path / "logs" / "host.log").read_text(encoding="utf-8")
    assert "stacked with fake" in log
    assert "subs 2" in log


def test_start_scripts_call_the_host_modules() -> None:
    host = (MAC / "start_host.command").read_text(encoding="utf-8")
    uploader = (MAC / "start_uploader.command").read_text(encoding="utf-8")
    assert "python -m host.core.run" in host
    assert "python -m host.uploader.run" in uploader
    assert "--no-browser" not in host
    stop = (MAC / "stop_host.command").read_text(encoding="utf-8")
    assert "SIGTERM" in stop or "kill -TERM" in stop
    assert "sudo" not in stop
