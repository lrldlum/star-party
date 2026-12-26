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
    assert plist["NSHumanReadableCopyright"] == "Copyright © 2026 Polaroy Technologies LLC. All rights reserved."
    assert plist["CFBundleIdentifier"] == "com.polaroy.starparty.host"
    assert info_plist.unexpected_privacy_keys(plist) == []
    assert "NSCameraUsageDescription" not in plist
    assert "NSLocationUsageDescription" not in plist
    assert plist["CFBundleIconFile"] == "starparty_app.icns"
    spec = (MAC / "StarPartyHost.spec").read_text(encoding="utf-8")
    assert "starparty_app.icns" in spec
    assert "icon=None" not in spec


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
        "TestFlight",
        "Mac App Store",
        "POLAROY TECHNOLOGIES LLC",
        "build_local.sh",
        "sign_notarize_local.sh",
        "docs/MAC_LOCAL_BUILD.md",
        "mac_signing",
        "starparty-notary",
        "Open Anyway",
    ):
        assert phrase in text, phrase
    guide = (ROOT / "docs" / "MAC_LOCAL_BUILD.md").read_text(encoding="utf-8")
    for phrase in (
        "store-credentials",
        "keychain-profile",
        "Developer ID Application",
        "Account Holder",
        "Manage Certificates",
        "python@3.12",
        "smoke passed active=metal",
    ):
        assert phrase in guide, phrase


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
        MAC / "sign_notarize_local.sh",
        MAC / "build_local.sh",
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
    for name in (
        "sign_and_notarize.sh",
        "sign_notarize_local.sh",
        "build_local.sh",
        "set-mac-signing-secrets.sh",
        "build_app.sh",
    ):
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


def test_mac_workflow_is_dispatch_only() -> None:
    text = (ROOT / ".github" / "workflows" / "mac.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in text
    assert "pull_request:" not in text
    assert "host-alpha-*" not in text
    assert "github.event_name" not in text


def test_local_build_scripts_refuse_this_linux_host() -> None:
    for name in ("build_local.sh", "sign_notarize_local.sh"):
        proc = subprocess.run(
            ["bash", str(MAC / name)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 2, proc.stderr
        assert "Mac" in proc.stderr


def test_set_secrets_is_deprecated(tmp_path: Path) -> None:
    text = (MAC / "set-mac-signing-secrets.sh").read_text(encoding="utf-8")
    assert "gh secret set" not in text
    assert "Deprecated" in text
    proc = subprocess.run(
        ["bash", str(MAC / "set-mac-signing-secrets.sh")],
        check=False,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
    )
    assert proc.returncode == 1
    assert "build_local.sh" in proc.stderr
    assert "sign_notarize_local.sh" in proc.stderr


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
    assert main(["--set", "signed", str(path)]) == 0
    set_mac_signing(path, "signed")
    signed = read_build_info(path)
    assert signed["mac_signing"] == "signed"
    assert main(["--set", "notarized", str(path)]) == 0
    set_mac_signing(path, "notarized")
    notarized = read_build_info(path)
    assert notarized["mac_signing"] == "notarized"
    assert notarized["version"] == "0.1.0"
    assert notarized["git"] == "abc123"
    with pytest.raises(ValueError):
        set_mac_signing(path, "skipped")
    with pytest.raises(ValueError):
        write_build_info(tmp_path / "other.json", mac_signing="skipped", version="0", git="x")


def test_mac1_notarytool_failure_does_not_say_notarized(tmp_path: Path) -> None:
    """MAC-1: a failed notarytool leaves mac_signing unsigned or signed, not notarized."""
    import json

    app = tmp_path / "Star Party Host.app"
    info = app / "Contents" / "Resources" / "build_info.json"
    info.parent.mkdir(parents=True)
    info.write_text(
        json.dumps({"version": "0.1.0", "git": "abc", "arch": "arm64", "mac_signing": "unsigned"}) + "\n",
        encoding="utf-8",
    )
    parent = tmp_path / "build_info.json"
    parent.write_text(info.read_text(encoding="utf-8"), encoding="utf-8")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "base64").write_text(
        "#!/bin/sh\npython3 -c 'import sys,base64; sys.stdout.buffer.write(base64.b64decode(sys.stdin.buffer.read()))'\n",
        encoding="utf-8",
    )
    (bindir / "security").write_text(
        "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$SECURITY_ARGV\"\n"
        "if [ \"$1\" = \"find-identity\" ]; then\n"
        "  echo \"  1) ABC \\\"Developer ID Application: Test ($APPLE_TEAM_ID)\\\"\"\n"
        "fi\nexit 0\n",
        encoding="utf-8",
    )
    (bindir / "file").write_text("#!/bin/sh\necho data\nexit 0\n", encoding="utf-8")
    (bindir / "codesign").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (bindir / "ditto").write_text("#!/bin/bash\ntouch \"${@: -1}\"\nexit 0\n", encoding="utf-8")
    (bindir / "xcrun").write_text(
        "#!/bin/sh\nif [ \"$1\" = \"notarytool\" ]; then echo 'notarytool failed' >&2; exit 1; fi\nexit 0\n",
        encoding="utf-8",
    )
    (bindir / "spctl").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    for tool in bindir.iterdir():
        tool.chmod(0o755)
    key = tmp_path / "key.pem"
    cert = tmp_path / "cert.pem"
    p12 = tmp_path / "cert.p12"
    subprocess.run(
        ["openssl", "req", "-new", "-x509", "-nodes", "-keyout", str(key), "-out", str(cert), "-subj", "/CN=Test", "-days", "1"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["openssl", "pkcs12", "-export", "-inkey", str(key), "-in", str(cert), "-out", str(p12), "-passout", "pass:test-p12-secret"],
        check=True,
        capture_output=True,
    )
    encoded = subprocess.run(
        ["python3", "-c", "import sys,base64; sys.stdout.buffer.write(base64.b64encode(sys.stdin.buffer.read()))"],
        check=True,
        capture_output=True,
        input=p12.read_bytes(),
    )
    certificate = encoded.stdout.decode("ascii")
    argv_log = tmp_path / "security-argv.txt"
    env = {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "SECURITY_ARGV": str(argv_log),
        "MACOS_CERT_P12_BASE64": certificate,
        "MACOS_CERT_PASSWORD": "test-p12-secret",
        "ASC_KEY_ID": "KEYID",
        "ASC_ISSUER_ID": "ISSUER",
        "ASC_KEY_P8_BASE64": certificate,
        "APPLE_TEAM_ID": "TEAMID1234",
    }
    proc = subprocess.run(
        ["bash", str(MAC / "sign_and_notarize.sh"), str(app), str(tmp_path / "out.zip")],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "notarytool failed" in proc.stderr, proc.stdout + proc.stderr
    for path in (info, parent):
        assert json.loads(path.read_text(encoding="utf-8"))["mac_signing"] != "notarized"
    logged = argv_log.read_text(encoding="utf-8") if argv_log.is_file() else ""
    assert "test-p12-secret" not in logged
    assert "test-p12-secret" not in proc.stdout
    assert "test-p12-secret" not in proc.stderr


def _tree_hash(root: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        rel = path.relative_to(root).as_posix()
        if rel == "Contents/CodeResources" or rel.startswith("Contents/_CodeSignature/"):
            continue
        digest.update(rel.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _signing_fakes(tmp_path: Path, *, notary_fails: bool) -> dict[str, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "base64").write_text(
        "#!/bin/sh\npython3 -c 'import sys,base64; sys.stdout.buffer.write(base64.b64decode(sys.stdin.buffer.read()))'\n",
        encoding="utf-8",
    )
    (bindir / "security").write_text(
        "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$SECURITY_ARGV\"\n"
        "if [ \"$1\" = \"find-identity\" ]; then\n"
        "  echo \"  1) ABC \\\"Developer ID Application: Test ($APPLE_TEAM_ID)\\\"\"\n"
        "fi\nexit 0\n",
        encoding="utf-8",
    )
    (bindir / "file").write_text("#!/bin/sh\necho data\nexit 0\n", encoding="utf-8")
    (bindir / "codesign").write_text(
        "#!/bin/bash\n"
        "target=\"${@: -1}\"\n"
        "case \" $* \" in\n"
        "  *\" --force \"*)\n"
        "    if [ -d \"$target\" ]; then python3 \"$HASH_TOOL\" \"$target\" > \"$SEAL_HASH\"; fi\n"
        "    ;;\n"
        "esac\n"
        "exit 0\n",
        encoding="utf-8",
    )
    (bindir / "ditto").write_text(
        "#!/bin/bash\n"
        "if [ -n \"$DITTO_LOG\" ]; then printf '%s\\n' \"$*\" >> \"$DITTO_LOG\"; fi\n"
        "if [ \"$1\" = \"-x\" ]; then mkdir -p \"${@: -1}/Star Party Host.app\"; exit 0; fi\n"
        "touch \"${@: -1}\"\nexit 0\n",
        encoding="utf-8",
    )
    fail = "echo 'notarytool failed' >&2; exit 1" if notary_fails else "exit 0"
    (bindir / "xcrun").write_text(
        "#!/bin/bash\n"
        f"if [ \"$1\" = \"notarytool\" ]; then {fail}; fi\n"
        "if [ \"$1\" = \"stapler\" ]; then\n"
        "  app=\"${@: -1}\"\n"
        "  mkdir -p \"$app/Contents/_CodeSignature\"\n"
        "  printf ticket > \"$app/Contents/CodeResources\"\n"
        "  printf ticket > \"$app/Contents/_CodeSignature/CodeResources\"\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    (bindir / "spctl").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (bindir / "mktemp").write_text(
        "#!/bin/bash\nif [ \"$1\" = \"-t\" ]; then /usr/bin/mktemp; exit 0; fi\nexec /usr/bin/mktemp \"$@\"\n",
        encoding="utf-8",
    )
    (bindir / "uname").write_text(
        "#!/bin/sh\nif [ \"$1\" = \"-s\" ]; then echo Darwin; exit 0; fi\nexec /usr/bin/uname \"$@\"\n",
        encoding="utf-8",
    )
    hasher = tmp_path / "hash_tree.py"
    hasher.write_text(
        "import hashlib, sys\nfrom pathlib import Path\n"
        "root = Path(sys.argv[1])\n"
        "digest = hashlib.sha256()\n"
        "for path in sorted(item for item in root.rglob('*') if item.is_file()):\n"
        "    rel = path.relative_to(root).as_posix()\n"
        "    if rel == 'Contents/CodeResources' or rel.startswith('Contents/_CodeSignature/'):\n"
        "        continue\n"
        "    digest.update(rel.encode())\n"
        "    digest.update(path.read_bytes())\n"
        "sys.stdout.write(digest.hexdigest())\n",
        encoding="utf-8",
    )
    for tool in bindir.iterdir():
        tool.chmod(0o755)
    return {"bindir": str(bindir), "hasher": str(hasher)}


def test_mac2_signed_bundle_is_not_rewritten(tmp_path: Path) -> None:
    """MAC-2: post-sign steps must not change any file inside the .app."""
    import json

    app = tmp_path / "Star Party Host.app"
    info = app / "Contents" / "Resources" / "build_info.json"
    info.parent.mkdir(parents=True)
    info.write_text(
        json.dumps({"version": "0.1.0", "git": "abc", "arch": "arm64", "mac_signing": "unsigned"}) + "\n",
        encoding="utf-8",
    )
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / "host").write_bytes(b"binary")
    parent = tmp_path / "build_info.json"
    parent.write_text(info.read_text(encoding="utf-8"), encoding="utf-8")
    fakes = _signing_fakes(tmp_path, notary_fails=False)
    key = tmp_path / "key.pem"
    cert = tmp_path / "cert.pem"
    p12 = tmp_path / "cert.p12"
    subprocess.run(
        ["openssl", "req", "-new", "-x509", "-nodes", "-keyout", str(key), "-out", str(cert), "-subj", "/CN=Test", "-days", "1"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["openssl", "pkcs12", "-export", "-inkey", str(key), "-in", str(cert), "-out", str(p12), "-passout", "pass:test-p12-secret"],
        check=True,
        capture_output=True,
    )
    encoded = subprocess.run(
        ["python3", "-c", "import sys,base64; sys.stdout.buffer.write(base64.b64encode(sys.stdin.buffer.read()))"],
        check=True,
        capture_output=True,
        input=p12.read_bytes(),
    )
    certificate = encoded.stdout.decode("ascii")
    seal = tmp_path / "seal-hash.txt"
    env = {
        "PATH": f"{fakes['bindir']}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "SECURITY_ARGV": str(tmp_path / "security-argv.txt"),
        "HASH_TOOL": fakes["hasher"],
        "SEAL_HASH": str(seal),
        "MACOS_CERT_P12_BASE64": certificate,
        "MACOS_CERT_PASSWORD": "test-p12-secret",
        "ASC_KEY_ID": "KEYID",
        "ASC_ISSUER_ID": "ISSUER",
        "ASC_KEY_P8_BASE64": certificate,
        "APPLE_TEAM_ID": "TEAMID1234",
        "STARPARTY_SIGN_IDENTITY": "Developer ID Application: Test",
    }
    proc = subprocess.run(
        ["bash", str(MAC / "sign_and_notarize.sh"), str(app), str(tmp_path / "out.zip")],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert seal.is_file(), proc.stdout + proc.stderr
    assert seal.read_text(encoding="utf-8") == _tree_hash(app)
    assert json.loads(info.read_text(encoding="utf-8"))["mac_signing"] == "signed"
    assert json.loads(parent.read_text(encoding="utf-8"))["mac_signing"] == "notarized"
    unsigned = json.dumps({"version": "0.1.0", "git": "abc", "arch": "arm64", "mac_signing": "unsigned"}) + "\n"
    info.write_text(unsigned, encoding="utf-8")
    parent.write_text(unsigned, encoding="utf-8")
    seal.unlink()
    local = subprocess.run(
        ["bash", str(MAC / "sign_notarize_local.sh"), str(app), str(tmp_path / "local.zip")],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert local.returncode == 0, local.stdout + local.stderr
    assert seal.read_text(encoding="utf-8") == _tree_hash(app)
    assert json.loads(info.read_text(encoding="utf-8"))["mac_signing"] == "signed"
    assert json.loads(parent.read_text(encoding="utf-8"))["mac_signing"] == "notarized"


def _local_sign_env(tmp_path: Path, fakes: dict[str, str]) -> dict[str, str]:
    key = tmp_path / "key.pem"
    cert = tmp_path / "cert.pem"
    p12 = tmp_path / "cert.p12"
    subprocess.run(
        ["openssl", "req", "-new", "-x509", "-nodes", "-keyout", str(key), "-out", str(cert), "-subj", "/CN=Test", "-days", "1"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["openssl", "pkcs12", "-export", "-inkey", str(key), "-in", str(cert), "-out", str(p12), "-passout", "pass:test-p12-secret"],
        check=True,
        capture_output=True,
    )
    encoded = subprocess.run(
        ["python3", "-c", "import sys,base64; sys.stdout.buffer.write(base64.b64encode(sys.stdin.buffer.read()))"],
        check=True,
        capture_output=True,
        input=p12.read_bytes(),
    )
    return {
        "PATH": f"{fakes['bindir']}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "SECURITY_ARGV": str(tmp_path / "security-argv.txt"),
        "HASH_TOOL": fakes["hasher"],
        "SEAL_HASH": str(tmp_path / "seal-hash.txt"),
        "MACOS_CERT_P12_BASE64": encoded.stdout.decode("ascii"),
        "MACOS_CERT_PASSWORD": "test-p12-secret",
        "ASC_KEY_ID": "KEYID",
        "ASC_ISSUER_ID": "ISSUER",
        "ASC_KEY_P8_BASE64": encoded.stdout.decode("ascii"),
        "APPLE_TEAM_ID": "TEAMID1234",
        "STARPARTY_SIGN_IDENTITY": "Developer ID Application: Test",
    }


def test_local_sign_picks_the_zip_for_this_git_and_rewrites_parent_info(tmp_path: Path) -> None:
    """MAC-3: no zip argument selects StarPartyHost-mac-<git>.zip, and the parent build_info is rewritten."""
    import json

    app = tmp_path / "Star Party Host.app"
    info = app / "Contents" / "Resources" / "build_info.json"
    info.parent.mkdir(parents=True)
    info.write_text(
        json.dumps({"version": "0.1.0", "git": "abc123", "arch": "arm64", "mac_signing": "unsigned"}) + "\n",
        encoding="utf-8",
    )
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / "host").write_bytes(b"binary")
    parent = tmp_path / "build_info.json"
    parent.write_text(
        json.dumps({"version": "9.9.9", "git": "stale", "arch": "arm64", "mac_signing": "notarized"}) + "\n",
        encoding="utf-8",
    )
    current = tmp_path / "StarPartyHost-mac-abc123.zip"
    old = tmp_path / "StarPartyHost-mac-stale.zip"
    current.write_bytes(b"current")
    old.write_bytes(b"old")
    fakes = _signing_fakes(tmp_path, notary_fails=False)
    env = _local_sign_env(tmp_path, fakes)
    log = tmp_path / "ditto.log"
    env["DITTO_LOG"] = str(log)
    proc = subprocess.run(
        ["bash", str(MAC / "sign_notarize_local.sh"), str(app)],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    written = json.loads(parent.read_text(encoding="utf-8"))
    assert written["git"] == "abc123"
    assert written["version"] == "0.1.0"
    assert written["mac_signing"] == "notarized"
    assert old.read_bytes() == b"old"
    assert f"zip={current}" in proc.stdout

    # find -name treats the git field as a pattern, so two archives must fail closed.
    info.write_text(
        json.dumps({"version": "0.1.0", "git": "*", "arch": "arm64", "mac_signing": "unsigned"}) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "StarPartyHost-mac-one.zip").write_bytes(b"a")
    (tmp_path / "StarPartyHost-mac-two.zip").write_bytes(b"b")
    log.write_text("", encoding="utf-8")
    many = subprocess.run(
        ["bash", str(MAC / "sign_notarize_local.sh"), str(app)],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert many.returncode == 1, many.stdout + many.stderr
    assert "exactly one" in many.stderr
    assert (tmp_path / "StarPartyHost-mac-one.zip").read_bytes() == b"a"
    assert (tmp_path / "StarPartyHost-mac-two.zip").read_bytes() == b"b"
    assert "StarPartyHost-mac-one.zip" not in log.read_text(encoding="utf-8")


def test_a_write_after_signing_fails_the_seal(tmp_path: Path) -> None:
    """QA-TEST-MAC2: the seal is the tree at codesign --force. A later write no longer matches."""
    import json

    app = tmp_path / "Star Party Host.app"
    info = app / "Contents" / "Resources" / "build_info.json"
    info.parent.mkdir(parents=True)
    info.write_text(
        json.dumps({"version": "0.1.0", "git": "abc", "arch": "arm64", "mac_signing": "unsigned"}) + "\n",
        encoding="utf-8",
    )
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / "host").write_bytes(b"binary")
    parent = tmp_path / "build_info.json"
    parent.write_text(info.read_text(encoding="utf-8"), encoding="utf-8")
    fakes = _signing_fakes(tmp_path, notary_fails=False)
    script = (MAC / "sign_notarize_local.sh").read_text(encoding="utf-8")
    mutated = script.replace(
        'sign_macho "$APP"\n',
        'sign_macho "$APP"\nprintf mutated >> "$APP/Contents/MacOS/host"\n',
        1,
    )
    path = tmp_path / "sign_notarize_local.sh"
    path.write_text(mutated, encoding="utf-8")
    path.chmod(0o755)
    (tmp_path / "build_info.py").symlink_to(MAC / "build_info.py")
    (tmp_path / "entitlements.plist").symlink_to(MAC / "entitlements.plist")
    env = _local_sign_env(tmp_path, fakes)
    proc = subprocess.run(
        ["bash", str(path), str(app), str(tmp_path / "local.zip")],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    seal = (tmp_path / "seal-hash.txt").read_text(encoding="utf-8")
    assert seal != _tree_hash(app)
    assert b"mutated" in (app / "Contents" / "MacOS" / "host").read_bytes()


def test_ci_signing_does_not_put_the_p12_password_on_the_command_line() -> None:
    text = (MAC / "sign_and_notarize.sh").read_text(encoding="utf-8")
    assert '-P "$MACOS_CERT_PASSWORD"' not in text
    assert "env:MACOS_CERT_PASSWORD" in text
    workflow = (ROOT / ".github" / "workflows" / "mac.yml").read_text(encoding="utf-8")
    assert "actions: write" not in workflow


def test_build_and_sign_scripts_record_both_mac_signing_modes() -> None:
    """MAC-2: the bundle is sealed as signed. notarized is only the parent file, after validate."""
    build = (MAC / "build_app.sh").read_text(encoding="utf-8")
    sign = (MAC / "sign_and_notarize.sh").read_text(encoding="utf-8")
    assert "build_info.py" in build
    assert "--mac-signing unsigned" in build
    assert "Contents/Resources/build_info.json" in build
    assert "$STAGE/build_info.json" in build
    local = (MAC / "sign_notarize_local.sh").read_text(encoding="utf-8")
    bundle = '"$APP/Contents/Resources/build_info.json"'
    assert f"--set notarized {bundle}" not in sign
    assert "--set notarized \"$INFO\"" not in local
    assert sign.index(f"--set signed {bundle}") < sign.index('sign_macho "$APP"')
    assert sign.index('xcrun stapler validate "$APP"') < sign.index('--set notarized "$PARENT_INFO"')
    assert local.index("--set signed") < local.index("notarytool submit")
    assert local.index("stapler validate") < local.index('--set notarized "$PARENT_INFO"')
    assert "build_info.py" not in sign[: sign.index("if [ \"${SIGN_DRY_RUN:-}\" = \"1\" ]; then")]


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
