"""CPU-fallback smoke client for Star Party Host.app.

Launches the built executable with STARPARTY_HOME in a temp directory and the
Mac default STACK_BACKEND=auto. The GitHub runner has no Metal device, so the
auto probe must fall back to the CPU. Then checks health, a party, an invite,
two synthetic FITS uploads, a stack preview, and a clean stop. Prints no secret values.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def write_fits(path: Path, value: int) -> None:
    """A tiny 32x32 int16 FITS image. Stdlib only, so the client needs no astropy."""
    cards = [
        f"{'SIMPLE':<8}= {'T':>20}",
        f"{'BITPIX':<8}= {16:>20}",
        f"{'NAXIS':<8}= {2:>20}",
        f"{'NAXIS1':<8}= {32:>20}",
        f"{'NAXIS2':<8}= {32:>20}",
        f"{'EXTEND':<8}= {'T':>20}",
        "END",
    ]
    text = "".join(card.ljust(80) for card in cards)
    pad = (2880 - (len(text) % 2880)) % 2880
    header = text.encode("ascii") + b" " * pad
    data = struct.pack(">" + "h" * (32 * 32), *([value] * (32 * 32)))
    data_pad = (2880 - (len(data) % 2880)) % 2880
    path.write_bytes(header + data + b"\0" * data_pad)


class SmokeFailure(RuntimeError):
    pass


def _request(
    url: str,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes, str]:
    request = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read(), response.headers.get("Set-Cookie", "")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), ""


def _json(status: int, body: bytes) -> dict:
    if status >= 400:
        raise SmokeFailure(f"HTTP {status}")
    return json.loads(body.decode("utf-8"))


def run_smoke_flow(base_url: str, home: Path, process: subprocess.Popen[bytes] | None = None) -> None:
    """Drive the host API. `home` is STARPARTY_HOME. Raises SmokeFailure on a miss."""
    deadline = time.time() + 60
    health: dict | None = None
    while time.time() < deadline:
        if process is not None and process.poll() is not None:
            raise SmokeFailure(f"app exited early with code {process.returncode}")
        try:
            status, body, _cookie = _request(f"{base_url}/host/api/health")
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.2)
            continue
        if status == 200:
            health = json.loads(body.decode("utf-8"))
            break
        time.sleep(0.2)
    if not health or health.get("ok") is not True or health.get("mode") != "host" or health.get("api_version") != 1:
        raise SmokeFailure("health check did not return the host payload")

    secrets_path = home / "secrets.json"
    if not secrets_path.is_file():
        raise SmokeFailure("secrets.json was not created under STARPARTY_HOME")
    host_key = json.loads(secrets_path.read_text(encoding="utf-8"))["host_key"]
    status, _body, cookie = _request(
        f"{base_url}/host/api/session",
        method="POST",
        body=json.dumps({"key": host_key}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    if status != 200 or "sp_host=" not in cookie:
        raise SmokeFailure("host session was not accepted")
    session = cookie.split("sp_host=", 1)[1].split(";", 1)[0]
    admin = {"Cookie": f"sp_host={session}", "Content-Type": "application/json"}

    party = _json(
        *_request(
            f"{base_url}/host/api/party",
            method="PUT",
            body=json.dumps({"name": "CI smoke", "target": "M42"}).encode("utf-8"),
            headers=admin,
        )[:2]
    )
    stack_id = party["party"]["stack_id"]
    if not stack_id:
        raise SmokeFailure("party did not return a stack id")

    invite = _json(
        *_request(
            f"{base_url}/host/api/invites",
            method="POST",
            body=json.dumps({"label": "CI"}).encode("utf-8"),
            headers=admin,
        )[:2]
    )
    redeemed = _json(
        *_request(
            f"{base_url}/host/api/public/redeem",
            method="POST",
            body=json.dumps({"token": invite["token"], "device_name": "CI laptop"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )[:2]
    )
    device = {"Authorization": f"Bearer {redeemed['token']}", "Content-Type": "application/json"}

    frames = home / "frames"
    frames.mkdir(exist_ok=True)
    for index, value in enumerate((1000, 1200)):
        fits_path = frames / f"frame{index}.fits"
        write_fits(fits_path, value)
        blob = fits_path.read_bytes()
        digest = hashlib.sha256(blob).hexdigest()
        started = _json(
            *_request(
                f"{base_url}/api/stacks/{stack_id}/subs/stream",
                method="POST",
                body=json.dumps(
                    {
                        "upload_id": digest,
                        "filename": fits_path.name,
                        "size": len(blob),
                        "rig": "default",
                        "frame_type": "light",
                    }
                ).encode("utf-8"),
                headers=device,
            )[:2]
        )
        token = started["token"]
        put_status, _put_body, _ck = _request(
            f"{base_url}/api/stacks/{stack_id}/subs/stream/{token}",
            method="PUT",
            body=blob,
            headers={"Authorization": device["Authorization"], "Upload-Offset": "0", "Content-Type": "application/octet-stream"},
        )
        if put_status != 200:
            raise SmokeFailure("stream upload was not accepted")
        done = _json(
            *_request(
                f"{base_url}/api/stacks/{stack_id}/subs/stream/{token}/complete",
                method="POST",
                headers={"Authorization": device["Authorization"]},
            )[:2]
        )
        if done.get("subs") != index + 1:
            raise SmokeFailure("stack did not accept the frame")

    status_body = _json(*_request(f"{base_url}/host/api/status", headers=admin)[:2])
    stacks = status_body.get("stacks") or []
    if not stacks or stacks[0].get("subs") != 2:
        raise SmokeFailure("status did not report two subs")
    backend = status_body.get("backend") or {}
    active = backend.get("active")
    reason = str(backend.get("reason") or "")
    if backend.get("max_concurrent_stacks") != 1:
        raise SmokeFailure("max concurrent stacks was not 1")
    if active == "cpu" and reason not in {"metal unavailable, CPU", "STACK_BACKEND=cpu"} and not str(reason).startswith("MLX not available"):
        raise SmokeFailure("auto probe did not record a clean CPU fallback")
    if active == "metal" and reason != "ok":
        raise SmokeFailure("auto probe selected Metal without a clean result")
    if active not in {"cpu", "metal"} or "Traceback" in reason:
        raise SmokeFailure("auto probe did not return a backend")

    preview_status, preview, _ck = _request(
        f"{base_url}/api/stacks/{stack_id}/live/preview.jpg",
        headers={"Authorization": device["Authorization"]},
    )
    if preview_status != 200 or not preview.startswith(b"\xff\xd8"):
        raise SmokeFailure("preview was not a JPEG")

    log_text = (home / "logs" / "host.log").read_text(encoding="utf-8")
    if "stacked with astropy" not in log_text and "stacked with fake" not in log_text:
        raise SmokeFailure("stack library was not recorded")
    if host_key in log_text or invite["token"] in log_text or redeemed["token"] in log_text:
        raise SmokeFailure("a secret was written to the log")


def _redact(text: str) -> str:
    # Keep failure output free of host keys and tokens.
    import re

    text = re.sub(r"spi_[A-Za-z0-9_\-]+", "spi_<redacted>", text)
    text = re.sub(r'"host_key"\s*:\s*"[^"]+"', '"host_key": "<redacted>"', text)
    return text


def launch_app(app: Path, home: Path, *, real_probe: bool = False) -> subprocess.Popen[bytes]:
    executable = app / "Contents" / "MacOS" / "StarPartyHost"
    if not executable.is_file():
        raise SmokeFailure(f"app executable is missing: {executable}")
    env = os.environ.copy()
    env["STARPARTY_HOME"] = str(home)
    env.pop("STACK_BACKEND", None)
    env["STARPARTY_CI_SMOKE"] = "1"
    if real_probe:
        env["STARPARTY_REAL_PROBE"] = "1"
    else:
        env.pop("STARPARTY_REAL_PROBE", None)
    env.pop("STARPARTY_PLATFORM", None)
    output = (home / "process-output.txt").open("wb")
    try:
        return subprocess.Popen(
            [str(executable), "--no-browser"],
            env=env,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    finally:
        output.close()


def stop_app(home: Path, repo_root: Path) -> None:
    script = repo_root / "packaging" / "mac" / "stop_host.command"
    completed = subprocess.run(
        ["/bin/bash", str(script)],
        env={**os.environ, "STARPARTY_HOME": str(home)},
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise SmokeFailure("Stop Star Party Host.command failed: " + _redact(completed.stderr))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CPU smoke test for Star Party Host.app")
    parser.add_argument("--app", required=True, help="Path to Star Party Host.app")
    parser.add_argument("--home", required=True, help="Empty STARPARTY_HOME directory")
    parser.add_argument(
        "--allow-metal",
        action="store_true",
        help="Run the real Metal probe. CI omits this and requires the CPU fallback.",
    )
    args = parser.parse_args(argv)
    app = Path(args.app)
    home = Path(args.home)
    home.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parents[2]
    process = launch_app(app, home, real_probe=args.allow_metal)
    try:
        run_smoke_flow("http://127.0.0.1:8741", home, process)
        stop_app(home, repo_root)
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            raise SmokeFailure("the app did not exit after SIGTERM")
        if (home / "host.pid").exists():
            raise SmokeFailure("pidfile was left behind")
        log_text = (home / "logs" / "host.log").read_text(encoding="utf-8")
        if "mlx_imported=yes" not in log_text or "mlx=0.32.5" not in log_text:
            raise SmokeFailure("MLX 0.32.5 was not imported inside the app")
        if "ImportError" in log_text:
            raise SmokeFailure("MLX import failed inside the frozen app")
        probe_lines = [line for line in log_text.splitlines() if line.startswith("auto probe:")]
        for line in probe_lines:
            print(line)
        metal_ok = any("active=metal" in line and "reason=ok" in line for line in probe_lines)
        cpu_ok = "metal unavailable, CPU" in log_text
        if args.allow_metal:
            if not metal_ok and not cpu_ok:
                raise SmokeFailure("auto probe was neither Metal nor the CPU fallback")
        elif not cpu_ok:
            raise SmokeFailure("auto probe did not report metal unavailable, CPU")
    except Exception as exc:  # noqa: BLE001
        log_path = home / "logs" / "host.log"
        log_text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
        output_path = home / "process-output.txt"
        output_text = output_path.read_text(encoding="utf-8", errors="replace") if output_path.is_file() else ""
        sys.stderr.write(_redact(f"{type(exc).__name__}: {exc}\n"))
        if log_text:
            sys.stderr.write(_redact(log_text[-4000:]) + "\n")
        if output_text:
            sys.stderr.write(_redact(output_text[-4000:]) + "\n")
        if process.poll() is None:
            process.kill()
        return 1
    if args.allow_metal and metal_ok:
        print("smoke passed active=metal")
    else:
        print("CPU smoke passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
