"""CPU install and smoke test for the Windows zip. Run on windows-latest.

Unzips into a temp dir, runs setup.bat -CpuOnly, checks the platform module, runs the
CUDA code path through the fake CuPy shim, and (when host.core is on the tree) calls
/host/api/health, creates a party, redeems an invite and uploads two small FITS.
Compares firewall-rule and service counts before and after. Writes a redacted log.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

CLOUDFLARED_SHA256 = "555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113"


def firewall_rule_count(text: str) -> int:
    return len(re.findall(r"(?im)^Rule Name:", text))


def redact(text: str) -> str:
    text = re.sub(r"spi_[A-Za-z0-9_\-]+", "spi_[redacted]", text)
    text = re.sub(r"(?i)(bearer\s+)\S+", r"\1[redacted]", text)
    text = re.sub(r"(?i)(\"key\"\s*:\s*\")[^\"]*", r"\1[redacted]", text)
    text = re.sub(r"(?i)(\"(?:host_key|jwt_secret|token)\"\s*:\s*\")[^\"]*", r"\1[redacted]", text)
    text = re.sub(r"#key=[^\s\"']+", "#key=[redacted]", text)
    return text


def write_fits(path: Path, value: int) -> None:
    """8x8 int16 FITS light. Header starts with the SIMPLE card the host checks."""
    cards = [
        "SIMPLE  =                    T",
        "BITPIX  =                   16",
        "NAXIS   =                    2",
        "NAXIS1  =                    8",
        "NAXIS2  =                    8",
        "IMAGETYP= 'Light   '",
        "BAYERPAT= 'RGGB    '",
        "END",
    ]
    header = "".join(card.ljust(80) for card in cards).encode("ascii")
    pad = (2880 - (len(header) % 2880)) % 2880
    header += b" " * pad
    data = struct.pack(">" + "h" * 64, *([value] * 64))
    data += b"\0" * ((2880 - (len(data) % 2880)) % 2880)
    path.write_bytes(header + data)


def _run(cmd: list[str], env: dict | None = None, cwd: Path | None = None, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, cwd=cwd, env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout, check=False,
    )


def _snapshot(log) -> dict:
    fw = _run(["netsh", "advfirewall", "firewall", "show", "rule", "name=all"], timeout=180)
    services = _run(
        ["powershell", "-NoProfile", "-Command", "(Get-Service).Count"],
        timeout=120,
    )
    keys = {}
    for key in (r"HKCU\Software\StarPartyHost", r"HKLM\Software\StarPartyHost"):
        keys[key] = _run(["reg", "query", key], timeout=30).returncode == 0
    snap = {
        "firewall_rules": firewall_rule_count(fw.stdout or ""),
        "services": int((services.stdout or "0").strip() or "0"),
        "reg_keys": keys,
    }
    log(f"snapshot firewall_rules={snap['firewall_rules']} services={snap['services']} reg={keys}")
    return snap


def _request(method: str, url: str, body: dict | None = None, headers: dict | None = None, timeout: int = 30):
    data = None if body is None else json.dumps(body).encode("utf-8")
    hdrs = {"Accept": "application/json"}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, raw, dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def mint_user_jwt(secret: str, user_id: int, ttl_s: int = 3600) -> str:
    """HS256 user token the engine accepts. Stdlib only, so the smoke driver needs no PyJWT."""
    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

    header = b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = b64(json.dumps(
        {"uid": user_id, "typ": "user", "exp": int(time.time()) + ttl_s},
        separators=(",", ":"),
    ).encode())
    sig = b64(hmac.new(secret.encode("utf-8"), f"{header}.{payload}".encode("ascii"), hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def _insert_smoke_user(db_path: Path) -> int:
    deadline = time.time() + 20
    last: Exception | None = None
    while time.time() < deadline:
        try:
            conn = sqlite3.connect(db_path, timeout=5)
            try:
                conn.execute(
                    "INSERT INTO users (email, password_hash, display_name, share_consent, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    ("smoke@example.com", "!", "Smoke", 1, "2026-11-29 03:00:00"),
                )
                row = conn.execute("SELECT id FROM users WHERE email = ?", ("smoke@example.com",)).fetchone()
                conn.commit()
                if row is None:
                    raise RuntimeError("smoke user insert did not return an id")
                return int(row[0])
            finally:
                conn.close()
        except sqlite3.OperationalError as exc:
            last = exc
            time.sleep(0.3)
    raise RuntimeError(f"could not insert the smoke user into {db_path}: {last}")


def _upload_fits(base: str, stack_id: str, member: dict, home: Path, log) -> None:
    for index, value in enumerate((1000, 1100)):
        fits = home / f"frame_{index}.fits"
        write_fits(fits, value)
        payload = fits.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        status, raw, _hdr = _request(
            "POST", f"{base}/api/stacks/{stack_id}/subs/stream",
            {
                "upload_id": digest, "filename": fits.name, "size": len(payload),
                "rig": "default", "frame_type": "light",
            },
            member,
        )
        if status not in (200, 201):
            raise RuntimeError(f"stream open status {status} body={raw[:300]!r}")
        opened = json.loads(raw.decode("utf-8"))
        upload_token = opened["token"]
        offset = int(opened.get("offset") or 0)
        put = urllib.request.Request(
            f"{base}/api/stacks/{stack_id}/subs/stream/{upload_token}",
            data=payload[offset:],
            headers={
                "Authorization": member["Authorization"],
                "Upload-Offset": str(offset),
                "Content-Type": "application/octet-stream",
            },
            method="PUT",
        )
        try:
            with urllib.request.urlopen(put, timeout=60) as resp:
                put_status = resp.status
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"stream put status {exc.code} body={exc.read()[:300]!r}") from exc
        if put_status not in (200, 201, 204):
            raise RuntimeError(f"stream put status {put_status}")
        status, raw, _hdr = _request(
            "POST", f"{base}/api/stacks/{stack_id}/subs/stream/{upload_token}/complete",
            None, member,
        )
        if status not in (200, 201, 202, 204):
            raise RuntimeError(f"stream complete status {status} body={raw[:300]!r}")
        log(f"uploaded frame {index} bytes={len(payload)} complete={status}")


def _http_smoke(base: str, home: Path, log) -> None:
    deadline = time.time() + 90
    health = None
    while time.time() < deadline:
        try:
            status, raw, _hdr = _request("GET", f"{base}/host/api/health")
        except Exception:
            time.sleep(1)
            continue
        if status == 200:
            health = json.loads(raw.decode("utf-8"))
            break
        time.sleep(1)
    if not health or not health.get("ok"):
        raise RuntimeError(f"health did not become ok: {health}")
    log(f"health { {k: health.get(k) for k in ('ok', 'app', 'version', 'api_version', 'mode')} }")
    secrets_path = home / "secrets.json"
    if not secrets_path.is_file():
        raise RuntimeError("secrets.json was not created")
    secrets = json.loads(secrets_path.read_text(encoding="utf-8"))
    host_key = secrets.get("host_key")
    if not host_key:
        raise RuntimeError("secrets.json has no host_key")
    admin = {"Authorization": f"Bearer {host_key}"}
    status, raw, _hdr = _request("PUT", f"{base}/host/api/party", {"name": "Smoke party", "target": "M42"}, admin)
    if status != 200:
        raise RuntimeError(f"create party status {status}")
    party = json.loads(raw.decode("utf-8"))
    stack_id = (party.get("party") or {}).get("stack_id")
    if not stack_id:
        raise RuntimeError("party response has no stack_id")
    log(f"party stack_id={stack_id}")
    status, raw, _hdr = _request(
        "POST", f"{base}/host/api/invites",
        {"label": "smoke", "ttl_minutes": 240, "max_uses": 2}, admin,
    )
    if status not in (200, 201):
        raise RuntimeError(f"invite status {status}")
    invite = json.loads(raw.decode("utf-8"))
    token = invite.get("token")
    if not token:
        raise RuntimeError("invite response has no token")
    status, raw, _hdr = _request(
        "POST", f"{base}/host/api/public/redeem",
        {"token": token, "device_name": "smoke-guest"},
    )
    if status != 200:
        raise RuntimeError(f"redeem status {status}")
    redeemed = json.loads(raw.decode("utf-8"))
    device = redeemed.get("token")
    if not device:
        raise RuntimeError("redeem response has no device token")
    log("redeemed invite")
    # Guest invite tokens are not engine members yet. The stream API needs a signed-in user,
    # so the smoke inserts one row and signs a JWT with the host's jwt_secret.
    jwt_secret = secrets.get("jwt_secret")
    if not jwt_secret:
        raise RuntimeError("secrets.json has no jwt_secret")
    user_id = _insert_smoke_user(home / "data" / "db" / "host.sqlite")
    member = {"Authorization": "Bearer " + mint_user_jwt(jwt_secret, user_id)}
    party_id = (party.get("party") or {}).get("id")
    status, raw, _hdr = _request(
        "POST", f"{base}/api/stacks",
        {"name": "Smoke stack", "party_id": party_id},
        member,
    )
    if status not in (200, 201):
        raise RuntimeError(f"create stack status {status} body={raw[:300]!r}")
    created = json.loads(raw.decode("utf-8"))
    engine_id = created.get("id")
    if not engine_id:
        raise RuntimeError(f"create stack response has no id: {list(created)[:12]}")
    log(f"engine stack_id={engine_id}")
    _upload_fits(base, engine_id, member, home, log)
    deadline = time.time() + 20
    counts = {}
    while time.time() < deadline:
        status, raw, _hdr = _request("GET", f"{base}/api/stacks/{engine_id}", headers=member)
        if status != 200:
            raise RuntimeError(f"stack status {status} body={raw[:300]!r}")
        body = json.loads(raw.decode("utf-8"))
        counts = body.get("counts") or {}
        received = int(counts.get("accepted") or 0) + int(counts.get("processing") or 0)
        if received >= 2:
            break
        time.sleep(1)
    log(f"stack counts={counts}")
    status, raw, hdr = _request("GET", f"{base}/api/stacks/{engine_id}/live/preview.jpg", headers=member)
    ctype = (hdr.get("Content-Type") or hdr.get("content-type") or "")
    if status == 200 and raw and ("image" in ctype or raw[:2] == b"\xff\xd8"):
        log(f"preview bytes={len(raw)}")
    else:
        log(f"preview status={status}")


def _wait_for_base(log_path: Path, timeout_s: float = 90) -> str:
    deadline = time.time() + timeout_s
    pattern = re.compile(r"http://127\.0\.0\.1:(\d+)/host/")
    while time.time() < deadline:
        if log_path.is_file():
            text = log_path.read_text(encoding="utf-8", errors="replace")
            match = pattern.search(text)
            if match:
                return f"http://127.0.0.1:{match.group(1)}"
        time.sleep(0.25)
    raise RuntimeError("the host did not print its URL")


def _core_imports(python: Path, env: dict) -> bool:
    probe = _run([str(python), "-c", "import host.core.run"], env=env, timeout=60)
    return probe.returncode == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Windows CPU install and smoke test")
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--log-dir", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("smoke_test.py runs on Windows.", file=sys.stderr)
        return 2
    args.log_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []

    def log(msg: str) -> None:
        print(msg, flush=True)
        lines.append(msg)

    real_local = os.environ.get("LOCALAPPDATA", "")
    real_marker = Path(real_local) / "StarPartyHost" if real_local else None
    marker_before = real_marker.exists() if real_marker else False
    before = _snapshot(log)
    work = Path(tempfile.mkdtemp(prefix="starparty-smoke-"))
    host_proc: subprocess.Popen[str] | None = None
    try:
        with zipfile.ZipFile(args.zip) as archive:
            archive.extractall(work)
        kits = [p for p in work.iterdir() if p.is_dir() and p.name.startswith("StarPartyHost-")]
        if len(kits) != 1:
            raise RuntimeError(f"expected one kit folder, found {kits}")
        kit = kits[0]
        home = work / "home"
        scratch = work / "scratch"
        home.mkdir()
        scratch.mkdir()
        env = os.environ.copy()
        env["STARPARTY_NO_PAUSE"] = "1"
        env["STARPARTY_HOME"] = str(home)
        env["STARPARTY_APP"] = str(kit)
        env["STARPARTY_CPU_ONLY"] = "1"
        env["STACK_BACKEND"] = "cpu"
        env["TEMP"] = str(scratch)
        env["TMP"] = str(scratch)
        env["PIP_CACHE_DIR"] = str(work / "pip-cache")
        env["LOCALAPPDATA"] = str(work / "localappdata")
        env["PYTHONPATH"] = os.pathsep.join([str(kit / "app"), str(kit / "app" / "backend"), str(kit)])
        env["PYTHONUNBUFFERED"] = "1"
        env["STARPARTY_PORT"] = "0"
        (home / "config.json").write_text(json.dumps({
            "schema_version": 1,
            "stack_backend": "cpu",
            "disk_cap_gb": 0,
            "min_free_gb": 0,
        }), encoding="utf-8")
        log(f"running setup.bat -CpuOnly in {kit}")
        setup = _run(["cmd", "/c", "setup.bat", "-CpuOnly"], env=env, cwd=kit, timeout=900)
        (args.log_dir / "setup.out.txt").write_text(redact((setup.stdout or "") + "\n" + (setup.stderr or "")), encoding="utf-8")
        log(f"setup exit {setup.returncode}")
        if setup.returncode != 0:
            raise RuntimeError("setup.bat -CpuOnly failed")
        if "Setup finished" not in (setup.stdout or ""):
            raise RuntimeError("setup output did not contain Setup finished")
        venv_python = kit / "venv" / "Scripts" / "python.exe"
        if not venv_python.is_file():
            raise RuntimeError("venv python.exe missing")
        cloudflared = kit / "bin" / "cloudflared.exe"
        digest = hashlib.sha256(cloudflared.read_bytes()).hexdigest()
        if digest != CLOUDFLARED_SHA256:
            raise RuntimeError("cloudflared.exe sha256 mismatch")
        log(f"cloudflared bytes={cloudflared.stat().st_size} sha256 ok")
        platform = _run(
            [str(venv_python), "-c",
             "from host.platform.windows import WindowsPlatform; p=WindowsPlatform(); "
             "assert p.name=='windows'; assert p.gpu_backends()==['cuda','cpu']; "
             "assert p.default_max_concurrent_stacks()==2; "
             "assert 'Allow access' in (p.firewall_hint(8741) or ''); "
             "print('PLATFORM_OK', p.root_dir())"],
            env=env, cwd=kit, timeout=60,
        )
        log(platform.stdout.strip())
        if platform.returncode != 0 or "PLATFORM_OK" not in (platform.stdout or ""):
            raise RuntimeError(f"platform check failed: {platform.stderr}")
        check = _run([str(venv_python), str(kit / "cuda_check.py")], env=env, cwd=kit, timeout=120)
        log(check.stdout.strip())
        if check.returncode != 0 or "CPU only" not in (check.stdout or ""):
            raise RuntimeError(f"expected a CPU-only CUDA check, got {check.stdout!r} {check.stderr!r}")
        gpu = _run(
            [str(venv_python), str(args.repo / "packaging" / "windows" / "check_gpu.py"),
             "--fake-cupy", "--frames", "2", "--width", "640", "--height", "480"],
            env=env, cwd=args.repo, timeout=600,
        )
        (args.log_dir / "check_gpu.out.txt").write_text(redact((gpu.stdout or "") + "\n" + (gpu.stderr or "")), encoding="utf-8")
        log("check_gpu exit %s" % gpu.returncode)
        if gpu.returncode != 0:
            raise RuntimeError("check_gpu.py --fake-cupy failed")
        diff_line = [line for line in (gpu.stdout or "").splitlines() if line.startswith("MAX_ABS_DIFF")]
        if not diff_line:
            raise RuntimeError("check_gpu did not print MAX_ABS_DIFF")
        diff = float(diff_line[-1].split()[-1])
        if diff > 1e-6:
            raise RuntimeError(f"fake-cupy max abs diff {diff} (expected about 0)")
        log(diff_line[-1])
        if not _core_imports(venv_python, env):
            raise RuntimeError("host.core.run did not import; the HTTP smoke needs core")
        log("starting start_host.bat")
        host_log_path = home / "host-stdout.log"
        host_log = open(host_log_path, "w", encoding="utf-8")
        host_proc = subprocess.Popen(
            ["cmd", "/c", "start_host.bat", "--no-browser", "--stubs", "--root", str(home)],
            cwd=kit, env=env, stdout=host_log, stderr=subprocess.STDOUT,
        )
        try:
            base = _wait_for_base(host_log_path)
            log(f"host base {base}")
            _http_smoke(base, home, log)
        finally:
            host_log.close()
        log("HTTP smoke passed")
    except Exception as exc:
        log(f"SMOKE FAILED: {exc.__class__.__name__}: {exc}")
        (args.log_dir / "smoke.log").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
        return 1
    finally:
        if host_proc is not None and host_proc.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(host_proc.pid)], capture_output=True, check=False)
            try:
                host_proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                pass
        host_stdout = work / "home" / "host-stdout.log"
        if host_stdout.is_file():
            (args.log_dir / "host-stdout.log").write_text(redact(host_stdout.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
        after = _snapshot(log)
        shutil.rmtree(work, ignore_errors=True)
    if after["firewall_rules"] != before["firewall_rules"]:
        log(f"firewall rule count changed {before['firewall_rules']} -> {after['firewall_rules']}")
        (args.log_dir / "smoke.log").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
        return 1
    if after["services"] != before["services"]:
        log(f"service count changed {before['services']} -> {after['services']}")
        (args.log_dir / "smoke.log").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
        return 1
    if after["reg_keys"] != before["reg_keys"]:
        log(f"registry presence changed {before['reg_keys']} -> {after['reg_keys']}")
        (args.log_dir / "smoke.log").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
        return 1
    if real_marker and real_marker.exists() and not marker_before:
        log(f"leftover data folder appeared at {real_marker}")
        (args.log_dir / "smoke.log").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
        return 1
    log("no firewall, service or StarPartyHost registry change")
    (args.log_dir / "smoke.log").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
