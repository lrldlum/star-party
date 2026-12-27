#!/usr/bin/env python3
"""Star Party web-installer / launcher.

Fetches a small latest.json manifest, downloads the platform payload, verifies
SHA-256, installs, and optionally launches Star Party. Stdlib only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlparse

APP_NAME = "Star Party"
PUBLISHER = "Polaroy Technologies LLC"
COPYRIGHT = "© 2026 Polaroy Technologies LLC"
PUBLISHER_WEBSITE = "https://polaroytech.com"
PUBLISHER_CONTACT = "info@polaroytech.com"
ABOUT_FOOTER = f"{COPYRIGHT}  ·  {PUBLISHER_WEBSITE}  ·  {PUBLISHER_CONTACT}"
DEFAULT_BASE = "https://app.polaroystarparty.com"
DEFAULT_GITHUB_MANIFEST = (
    "https://github.com/lrldlum/star-party/releases/latest/download/latest.json"
)
USER_AGENT = "StarPartyWebSetup/1.0"
ProgressFn = Callable[["Progress"], None]


class SetupError(Exception):
    """User-facing installer failure."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass
class Progress:
    stage: str
    message: str
    version: str = ""
    bytes_done: int = 0
    bytes_total: int = 0
    mbps: float = 0.0

    @property
    def fraction(self) -> float:
        if self.bytes_total <= 0:
            return 0.0
        return min(1.0, self.bytes_done / self.bytes_total)


@dataclass
class Options:
    channel: str = "stable"
    url: str = ""
    silent: bool = False
    launch: bool = True
    install_dir: str = ""
    platform_id: str = ""
    timeout: float = 30.0
    retries: int = 3
    fallback_github: bool = True
    cache_dir: str = ""


@dataclass
class Payload:
    version: str
    channel: str
    platform_id: str
    url: str
    sha256: str
    size: int
    filename: str
    kind: str
    raw: dict = field(default_factory=dict)


def detect_platform_id(override: str = "") -> str:
    if override:
        return override
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "windows":
        return "windows-amd64"
    if system == "darwin":
        if machine in {"arm64", "aarch64"}:
            return "macos-arm64"
        return "macos-x64"
    if machine in {"arm64", "aarch64"}:
        return "linux-arm64"
    return "linux-amd64"


def default_install_dir(platform_id: str) -> Path:
    if platform_id.startswith("windows"):
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "StarParty"
    if platform_id.startswith("macos"):
        return Path.home() / "Applications"
    return Path.home() / ".local" / "share" / "StarParty"


def default_manifest_urls(channel: str, explicit: str = "") -> list[str]:
    if explicit:
        return [explicit]
    env_url = os.environ.get("STARPARTY_MANIFEST_URL", "").strip()
    if env_url:
        return [env_url]
    base = os.environ.get("STARPARTY_DOWNLOAD_BASE", DEFAULT_BASE).rstrip("/")
    channel = (channel or "stable").strip() or "stable"
    if channel == "stable":
        primary = f"{base}/downloads/latest.json"
    else:
        primary = f"{base}/downloads/{channel}/latest.json"
    urls = [primary]
    github = os.environ.get("STARPARTY_GITHUB_MANIFEST", DEFAULT_GITHUB_MANIFEST).strip()
    if github and github not in urls:
        urls.append(github)
    return urls


def _ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context()


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require_download_url(newurl, "redirect URL")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _url_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_SafeRedirectHandler(), urllib.request.HTTPSHandler(context=_ssl_context()))


def http_get(url: str, timeout: float, dest: Path | None = None, progress: ProgressFn | None = None, version: str = "") -> bytes:
    require_download_url(url, "download URL")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with _url_opener().open(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            chunks: list[bytes] = []
            done = 0
            started = time.monotonic()
            last_emit = 0.0
            out = dest.open("wb") if dest is not None else None
            try:
                while True:
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    if out is not None:
                        out.write(chunk)
                    else:
                        chunks.append(chunk)
                    done += len(chunk)
                    now = time.monotonic()
                    if progress and (now - last_emit >= 0.1 or (total and done >= total)):
                        elapsed = max(now - started, 1e-6)
                        progress(
                            Progress(
                                stage="download",
                                message=f"Downloading {APP_NAME} {version}".strip(),
                                version=version,
                                bytes_done=done,
                                bytes_total=total,
                                mbps=(done / elapsed) / (1024 * 1024),
                            )
                        )
                        last_emit = now
            finally:
                if out is not None:
                    out.close()
            if dest is not None:
                return b""
            return b"".join(chunks)
    except urllib.error.HTTPError as exc:
        raise SetupError(
            f"The download server returned HTTP {exc.code} for {url}.",
            retryable=exc.code >= 500,
        ) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise SetupError(
            "Can't reach the Star Party download server. Check your internet connection and try again."
            f" ({reason})",
            retryable=True,
        ) from exc
    except TimeoutError as exc:
        raise SetupError(
            "The download timed out. Check your internet connection and try again.",
            retryable=True,
        ) from exc
    except OSError as exc:
        raise SetupError(
            f"The download failed: {exc}. Check your internet connection and try again.",
            retryable=True,
        ) from exc


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_manifest(data: bytes, platform_id: str, channel: str) -> Payload:
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SetupError("The download manifest is not valid JSON.") from exc
    if not isinstance(raw, dict):
        raise SetupError("The download manifest is not a JSON object.")
    version = str(raw.get("version") or "").strip()
    if not version:
        raise SetupError("The download manifest is missing a version.")
    manifest_channel = str(raw.get("channel") or channel or "stable")
    platforms = raw.get("platforms") or raw.get("artifacts") or {}
    if not isinstance(platforms, dict) or platform_id not in platforms:
        raise SetupError(f"The download manifest has no payload for {platform_id}.")
    entry = platforms[platform_id]
    if not isinstance(entry, dict):
        raise SetupError(f"The {platform_id} payload entry is invalid.")
    url = str(entry.get("url") or "").strip()
    sha256 = str(entry.get("sha256") or "").strip().lower()
    filename = safe_payload_filename(str(entry.get("filename") or Path(urlparse(url).path).name or "payload.bin"))
    kind = str(entry.get("kind") or _kind_from_name(filename)).strip().lower()
    size = int(entry.get("size") or 0)
    if not url:
        raise SetupError(f"The {platform_id} payload is missing a URL.")
    if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
        raise SetupError(f"The {platform_id} payload is missing a SHA-256 checksum.")
    return Payload(
        version=version,
        channel=manifest_channel,
        platform_id=platform_id,
        url=url,
        sha256=sha256,
        size=size,
        filename=filename,
        kind=kind,
        raw=entry,
    )


def _kind_from_name(filename: str) -> str:
    lower = filename.lower()
    if lower.endswith(".zip"):
        return "zip"
    if lower.endswith(".dmg"):
        return "dmg"
    if lower.endswith(".exe"):
        return "nsis"
    if lower.endswith(".msi"):
        return "msi"
    return "file"


def _loopback_host(hostname: str | None) -> bool:
    host = (hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def require_download_url(url: str, field: str = "download URL") -> str:
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password:
        return url
    if parsed.scheme == "http" and _loopback_host(parsed.hostname):
        return url
    raise SetupError(f"The {field} must use HTTPS.")


def safe_payload_filename(filename: str) -> str:
    raw = str(filename or "").strip()
    name = Path(raw).name
    if not name or name in {".", ".."} or "/" in raw or "\\" in raw or ".." in Path(raw).parts:
        raise SetupError("The download manifest filename is not a safe file name.")
    return name


def contained_cache_path(cache: Path, filename: str) -> Path:
    dest = (cache / safe_payload_filename(filename)).resolve()
    root = cache.resolve()
    if dest != root and root not in dest.parents:
        raise SetupError("The download path escaped the cache folder.")
    return dest


def resolve_payload_url(manifest_url: str, payload_url: str) -> str:
    parsed = urlparse(payload_url)
    if parsed.scheme in {"http", "https"}:
        return require_download_url(payload_url, "payload URL")
    joined = urljoin(manifest_url, payload_url)
    return require_download_url(joined, "payload URL")


def fetch_manifest(options: Options, progress: ProgressFn | None = None) -> tuple[Payload, str]:
    platform_id = detect_platform_id(options.platform_id)
    urls = default_manifest_urls(options.channel, options.url)
    if options.url:
        urls = [options.url]
    elif not options.fallback_github:
        urls = urls[:1]
    last_error: SetupError | None = None
    for url in urls:
        if progress:
            progress(Progress(stage="connect", message=f"Connecting to {url}"))
        attempts = max(1, options.retries)
        for attempt in range(1, attempts + 1):
            try:
                data = http_get(url, timeout=options.timeout)
                payload = parse_manifest(data, platform_id, options.channel)
                payload.url = resolve_payload_url(url, payload.url)
                return payload, url
            except SetupError as exc:
                last_error = exc
                if not exc.retryable or attempt >= attempts:
                    break
                time.sleep(min(2 ** (attempt - 1), 4))
    if last_error is None:
        raise SetupError("No download manifest URL is configured.")
    raise last_error


def download_payload(payload: Payload, dest: Path, options: Options, progress: ProgressFn | None = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_suffix(dest.suffix + ".partial")
    if partial.exists():
        partial.unlink()
    attempts = max(1, options.retries)
    last_error: SetupError | None = None
    for attempt in range(1, attempts + 1):
        try:
            if progress:
                progress(
                    Progress(
                        stage="download",
                        message=f"Downloading {APP_NAME} {payload.version}",
                        version=payload.version,
                        bytes_total=payload.size,
                    )
                )
            http_get(
                payload.url,
                timeout=options.timeout,
                dest=partial,
                progress=progress,
                version=payload.version,
            )
            if payload.size and partial.stat().st_size != payload.size:
                raise SetupError(
                    "The downloaded file size does not match the manifest.",
                    retryable=True,
                )
            if progress:
                progress(
                    Progress(
                        stage="verify",
                        message=f"Verifying SHA-256 for {APP_NAME} {payload.version}",
                        version=payload.version,
                    )
                )
            digest = sha256_file(partial)
            if digest != payload.sha256:
                partial.unlink(missing_ok=True)
                raise SetupError(
                    "The downloaded file failed SHA-256 verification and was deleted.",
                    retryable=attempt < attempts,
                )
            partial.replace(dest)
            return
        except SetupError as exc:
            last_error = exc
            if partial.exists():
                partial.unlink()
            if dest.exists():
                dest.unlink()
            if not exc.retryable or attempt >= attempts:
                break
            time.sleep(min(2 ** (attempt - 1), 4))
    if last_error is None:
        raise SetupError("The payload could not be downloaded.")
    raise last_error


def _extract_zip(archive: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in Path(name).parts:
                raise SetupError("The payload archive contains an unsafe path.")
        zf.extractall(target)


def _find_launch_target(install_dir: Path, platform_id: str) -> Path | None:
    candidates = []
    if platform_id.startswith("windows"):
        candidates = [
            install_dir / "StarParty.exe",
            install_dir / "Star Party" / "StarParty.exe",
        ]
    elif platform_id.startswith("macos"):
        candidates = [
            install_dir / "Star Party.app",
            install_dir / "StarParty.app",
        ]
    else:
        candidates = [
            install_dir / "StarParty",
            install_dir / "StarParty.exe",
            install_dir / "starparty",
        ]
    for path in candidates:
        if path.exists():
            return path
    return None


def _copy_tree(src: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dest / item.name
        if item.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(item, target)
        else:
            shutil.copy2(item, target)


def install_payload(payload: Payload, archive: Path, options: Options, progress: ProgressFn | None = None) -> Path:
    platform_id = payload.platform_id
    install_dir = Path(options.install_dir) if options.install_dir else default_install_dir(platform_id)
    if progress:
        progress(
            Progress(
                stage="install",
                message=f"Installing {APP_NAME} {payload.version}",
                version=payload.version,
            )
        )
    staging = Path(tempfile.mkdtemp(prefix="starparty-install-"))
    backup: Path | None = None
    try:
        if payload.kind in {"zip", "app-zip"}:
            extracted = staging / "extract"
            _extract_zip(archive, extracted)
            roots = [p for p in extracted.iterdir()]
            source = extracted
            if len(roots) == 1 and roots[0].is_dir() and not (extracted / "StarParty.exe").exists() and not (extracted / "Star Party.app").exists():
                source = roots[0]
            if install_dir.exists():
                backup = staging / "backup"
                shutil.copytree(install_dir, backup)
            try:
                if platform_id.startswith("macos") and (source / "Star Party.app").exists():
                    install_dir.mkdir(parents=True, exist_ok=True)
                    app_dest = install_dir / "Star Party.app"
                    if app_dest.exists():
                        shutil.rmtree(app_dest)
                    shutil.copytree(source / "Star Party.app", app_dest)
                else:
                    if install_dir.exists() and not platform_id.startswith("macos"):
                        # Replace program files only after the new tree is ready.
                        new_dir = staging / "new"
                        shutil.copytree(source, new_dir)
                        shutil.rmtree(install_dir)
                        shutil.move(str(new_dir), str(install_dir))
                    else:
                        install_dir.mkdir(parents=True, exist_ok=True)
                        _copy_tree(source, install_dir)
            except Exception:
                if backup and backup.exists():
                    if install_dir.exists():
                        shutil.rmtree(install_dir)
                    shutil.copytree(backup, install_dir)
                raise
        elif payload.kind in {"nsis", "exe"}:
            if platform.system().lower() != "windows" and not options.install_dir:
                raise SetupError("The Windows installer payload can only be run on Windows.")
            cmd = [str(archive), "/S"]
            if options.install_dir:
                cmd.append("/D=" + str(Path(options.install_dir)))
            elif os.environ.get("STARPARTY_TEST_INSTALL") == "1":
                cmd.append("/S")
            completed = subprocess.run(cmd, check=False)
            if completed.returncode != 0:
                raise SetupError(f"The Star Party installer exited with code {completed.returncode}.")
        elif payload.kind == "dmg":
            if platform.system() != "Darwin":
                raise SetupError("A macOS disk image can only be installed on a Mac.")
            _install_dmg(archive, install_dir)
        else:
            raise SetupError(f"Unsupported payload kind: {payload.kind}")
    except SetupError:
        raise
    except Exception as exc:
        raise SetupError(f"Install failed and the previous Star Party files were left unchanged: {exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _ensure_app_icon(install_dir, platform_id)
    if not options.install_dir:
        _create_app_shortcuts(install_dir, platform_id)
    return install_dir


def _icon_search_paths(filename: str) -> list[Path]:
    here = Path(__file__).resolve().parent
    roots = [
        here,
        here.parent / "assets" / "icons",
        Path.cwd() / "assets" / "icons",
    ]
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        roots.insert(0, Path(meipass))
    return [root / filename for root in roots]


def _ensure_app_icon(install_dir: Path, platform_id: str) -> None:
    if platform_id.startswith("macos"):
        dest = install_dir / "Star Party.app" / "Contents" / "Resources" / "starparty.icns"
        names = ("starparty_app.icns", "starparty.icns")
    else:
        dest = install_dir / "starparty.ico"
        names = ("starparty_app.ico", "starparty.ico")
    if dest.exists():
        return
    for name in names:
        for candidate in _icon_search_paths(name):
            if candidate.is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(candidate, dest)
                return


def _create_app_shortcuts(install_dir: Path, platform_id: str) -> None:
    if not platform_id.startswith("windows"):
        return
    target = _find_launch_target(install_dir, platform_id)
    if target is None:
        return
    icon = install_dir / "starparty.ico"
    desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
    start = Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Star Party"
    try:
        start.mkdir(parents=True, exist_ok=True)
        _write_windows_shortcut(desktop / "Star Party.lnk", target, icon if icon.is_file() else target)
        _write_windows_shortcut(start / "Star Party.lnk", target, icon if icon.is_file() else target)
    except OSError:
        return


def _write_windows_shortcut(link: Path, target: Path, icon: Path) -> None:
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([string]$args[0]); "
        "$s.TargetPath = [string]$args[1]; "
        "$s.WorkingDirectory = [string]$args[2]; "
        "$s.IconLocation = [string]$args[3]; "
        "$s.Save()"
    )
    subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
            str(link),
            str(target),
            str(target.parent),
            str(icon),
        ],
        check=False,
        capture_output=True,
    )


def _install_dmg(dmg: Path, install_dir: Path) -> None:
    mount = Path(tempfile.mkdtemp(prefix="starparty-dmg-"))
    try:
        subprocess.run(
            ["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mount), str(dmg)],
            check=True,
            capture_output=True,
        )
        app = mount / "Star Party.app"
        if not app.exists():
            raise SetupError("The disk image does not contain Star Party.app.")
        install_dir.mkdir(parents=True, exist_ok=True)
        dest = install_dir / "Star Party.app"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(app, dest, symlinks=True)
    except subprocess.CalledProcessError as exc:
        raise SetupError("The macOS disk image could not be opened.") from exc
    finally:
        subprocess.run(["hdiutil", "detach", str(mount), "-quiet"], check=False, capture_output=True)
        shutil.rmtree(mount, ignore_errors=True)


def launch_app(install_dir: Path, platform_id: str, progress: ProgressFn | None = None) -> None:
    target = _find_launch_target(install_dir, platform_id)
    if target is None:
        raise SetupError(f"Star Party was installed, but the launcher was not found in {install_dir}.")
    if progress:
        progress(Progress(stage="launch", message=f"Launching {APP_NAME}"))
    if platform_id.startswith("macos") and target.suffix == ".app":
        subprocess.Popen(["open", str(target)])
        return
    if platform_id.startswith("windows"):
        os.startfile(str(target))  # type: ignore[attr-defined]
        return
    mode = target.stat().st_mode
    if not mode & stat.S_IXUSR:
        target.chmod(mode | stat.S_IXUSR)
    subprocess.Popen([str(target)], cwd=str(install_dir))


def cleanup_file(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def run_setup(options: Options, progress: ProgressFn | None = None) -> Path:
    cache = Path(options.cache_dir) if options.cache_dir else Path(tempfile.mkdtemp(prefix="starparty-websetup-"))
    cache.mkdir(parents=True, exist_ok=True)
    payload_path: Path | None = None
    try:
        payload, _manifest_url = fetch_manifest(options, progress=progress)
        payload_path = contained_cache_path(cache, payload.filename)
        download_payload(payload, payload_path, options, progress=progress)
        install_dir = install_payload(payload, payload_path, options, progress=progress)
        if options.launch and not options.silent:
            launch_app(install_dir, payload.platform_id, progress=progress)
        elif options.launch and options.silent and os.environ.get("STARPARTY_SILENT_LAUNCH") == "1":
            launch_app(install_dir, payload.platform_id, progress=progress)
        if progress:
            progress(
                Progress(
                    stage="done",
                    message=f"{APP_NAME} {payload.version} is ready.",
                    version=payload.version,
                )
            )
        return install_dir
    finally:
        if payload_path is not None:
            cleanup_file(payload_path)
            cleanup_file(payload_path.with_suffix(payload_path.suffix + ".partial"))
        if not options.cache_dir:
            shutil.rmtree(cache, ignore_errors=True)


def print_about() -> None:
    print(f"{APP_NAME} Setup")
    print(f"Publisher: {PUBLISHER}")
    print(ABOUT_FOOTER)


def console_progress(progress: Progress) -> None:
    if progress.stage == "download" and progress.bytes_total:
        pct = int(progress.fraction * 100)
        done_mb = progress.bytes_done / (1024 * 1024)
        total_mb = progress.bytes_total / (1024 * 1024)
        line = (
            f"\r{progress.message}: {pct:3d}%  {done_mb:.1f}/{total_mb:.1f} MB  {progress.mbps:.1f} MB/s"
        )
        sys.stdout.write(line)
        sys.stdout.flush()
        if progress.bytes_done >= progress.bytes_total:
            sys.stdout.write("\n")
        return
    print(progress.message)


def parse_args(argv: list[str] | None = None) -> Options:
    parser = argparse.ArgumentParser(
        description="Download, verify, install, and launch Star Party.",
        epilog=f"{PUBLISHER}. {ABOUT_FOOTER}",
    )
    parser.add_argument("--about", action="store_true", help="Show publisher and copyright information.")
    parser.add_argument("--channel", default=os.environ.get("STARPARTY_CHANNEL", "stable"))
    parser.add_argument("--url", default="", help="Manifest URL. Skips production defaults.")
    parser.add_argument("--silent", action="store_true")
    parser.add_argument("--no-launch", action="store_true")
    parser.add_argument("--install-dir", default="")
    parser.add_argument("--platform", dest="platform_id", default="")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--no-github-fallback", action="store_true")
    parser.add_argument("--cache-dir", default="")
    args = parser.parse_args(argv)
    if args.about:
        print_about()
        raise SystemExit(0)
    return Options(
        channel=args.channel,
        url=args.url,
        silent=args.silent,
        launch=not args.no_launch,
        install_dir=args.install_dir,
        platform_id=args.platform_id,
        timeout=args.timeout,
        retries=args.retries,
        fallback_github=not args.no_github_fallback,
        cache_dir=args.cache_dir,
    )


def main(argv: list[str] | None = None) -> int:
    options = parse_args(argv)
    if not options.silent:
        print_about()
    progress = None if options.silent else console_progress
    try:
        run_setup(options, progress=progress)
        return 0
    except SetupError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Setup was cancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
