#!/usr/bin/env python3
"""Star Party automatic test cleanup (stdlib only; runs on the box host).

Every test run gets a REGISTRY (one JSONL file under /workspace/astro/testruns/). The run appends one line per thing
it creates (test account, compose project, container, process, temp path). At the end of the run, pass or fail, the
owner's trap calls `finish`, which removes exactly those things and verifies they are gone. If the owner died
without finishing (SIGKILL, box freeze, crash), `sweep` (run once at supervisor start, or by hand) finishes every
registry whose owner process is gone.

Matching is an explicit allowlist: only registered items, and every item must also pass the guards below. Nothing is
ever deleted as "everything except X". See CLEANUP.md.

  testclean.py new --label L [--owner PID]      -> prints the registry path (owner defaults to the parent pid)
  testclean.py add REG KIND key=value ... | KIND --json '{...}'
  testclean.py finish REG                        -> clean + verify; exit 0 only with zero leftovers
  testclean.py sweep [--dry-run] [--stale-live-hours H]
  testclean.py measure                           -> read-only listing of existing leftovers (deletes nothing)
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ASTRO = Path(os.environ.get("TC_ASTRO", "/workspace/astro"))
RUNS = Path(os.environ.get("TC_RUNS", str(ASTRO / "testruns")))
DONE = RUNS / "done"
LOG = Path(os.environ.get("TC_LOG", str(ASTRO / "testclean.log")))

# ---------------------------------------------------------------- hard never-touch list (enforced in code)
PROTECTED_USER_IDS = {4}
PROTECTED_EMAILS = {"justin.l.belanger@gmail.com"}
PROTECTED_PARTY_IDS = {3}
PROTECTED_STACK_IDS = {"fc32ed885bdb"}
LIVE_PROJECT = "repo"
LIVE_API = "http://127.0.0.1:8741"
LIVE_DB = "repo-db-1"
LIVE_DATA = ASTRO / "data" / "spool"
SPTEST_API = "http://127.0.0.1:8751"

EMAIL_RE = re.compile(r"^[a-z0-9._+-]+@example\.com$")
# compose projects a test may create; never the live 'repo'
PROJECT_RE = re.compile(r"^(sptest|sptest-[a-z0-9_-]+|tc-[a-z0-9_-]+)$")
# live service containers and anything else named repo-*
PROTECTED_CONTAINER_RE = re.compile(r"^(repo-|repo_)")
# processes never killed even if registered by mistake
PROTECTED_PROC_RE = re.compile(r"uvicorn.*(?<!\d)8741(?!\d)")  # the live api (not QA 18741/28741)
PROTECTED_PROC_MARKERS = ("supervisor.sh", "cf-edge-forward", "cloudflared", "dockerd", "containerd",
                          "postgres", "minio", "exec-daemon", "sand-", "tunnel-watchdog", "recover-stale-tunnel")

DENY_PATHS = [ASTRO / "backups", ASTRO / "data", ASTRO / "design", ASTRO / "deploy", ASTRO / "live_commit.txt",
              ASTRO / "STATE.md", Path("/home/box/.secrets"), Path("/workspace/secrets"), Path("/cursor"),
              Path("/workspace/reviewer")]
REPO_NAME_RE = re.compile(r"^repo(-[A-Za-z0-9_.-]+)?$")  # /workspace/astro/repo and every worktree
# QA's throwaway api data dirs are the only thing under /workspace/reviewer a run may register
QA_RUN_RE = re.compile(r"^/workspace/reviewer/starparty/run-[A-Za-z0-9_.-]+(/(data|pgdata)(/.*)?)?$")
ALLOW_ROOTS = [ASTRO / "testapi-data", RUNS, ASTRO / "tc-tmp", Path("/tmp"), Path("/var/tmp")]  # depth >= 1
ALLOW_DEEP_ROOTS = [ASTRO / "bigsim", ASTRO / "qa", ASTRO / "qa3", ASTRO / "qa4", ASTRO / "mem"]  # depth >= 2
MARKER = ".tc-owner"  # ownership marker a run drops in the dirs it registers: {"id", "started"}
TMP_DENY_NAMES = {".X11-unix", ".ICE-unix", ".font-unix", ".XIM-unix", ".Test-unix"}


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {msg}"
    try:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass
    print(line, file=sys.stderr)


def _under(p: Path, root: Path) -> bool:
    try:
        p.relative_to(root)
        return True
    except ValueError:
        return False


def _in_git_tree(p: Path) -> bool:
    for q in [p, *p.parents]:
        if q == Path("/") or q == Path("/workspace"):
            break
        if (q / ".git").exists():
            return True
    return False


QA_RUN_DIR_RE = re.compile(r"^/workspace/reviewer/starparty/run-[A-Za-z0-9_.-]+$")


def root_refusal(raw: str, declaring: bool = True) -> str | None:
    """None if a rig may declare `raw` as an extra allowlist root for its own run (tc_begin, TC_ALLOW_ROOTS).
    Restricted: a QA run-* dir, or a dir 2+ levels under /workspace or 1+ under /tmp that holds no protected path,
    is not inside one, is no repo/worktree/git tree and is not reached through a symlink."""
    if not raw or not raw.startswith("/"):
        return "not an absolute path"
    lex = Path(os.path.normpath(raw))
    rp = Path(os.path.realpath(raw))
    if rp != lex:
        return "symlinked root"
    if "secrets" in rp.parts or ".secrets" in rp.parts:
        return "secrets"
    if _in_git_tree(rp) or (rp / ".git").exists():
        return "git tree"
    if QA_RUN_DIR_RE.match(str(rp)):
        return None
    if not ((_under(rp, Path("/workspace")) and len(rp.parts) >= 4) or (_under(rp, Path("/tmp")) and len(rp.parts) >= 3)):
        return "roots must be 2+ levels under /workspace or 1+ under /tmp"
    for d in DENY_PATHS + [ASTRO, RUNS, Path("/home/box")]:
        if rp == d or _under(rp, d) and d != ASTRO or _under(d, rp):
            return f"overlaps protected path {d}"
    if _under(rp, ASTRO) and REPO_NAME_RE.match(rp.relative_to(ASTRO).parts[0]):
        return "repo/worktree"
    if _under(rp, Path("/tmp")) or not declaring:
        return None
    # outside /tmp and QA run dirs: only a FRESH dir (missing or empty when the run declares it), so a root can never
    # expose files that existed before the run (logs, reports, fixtures, someone else's project)
    try:
        if rp.exists() and (not rp.is_dir() or any(x.name != MARKER for x in rp.iterdir())):
            return "an existing non-empty dir can't be a root (declare a fresh dir, e.g. <lane>/tmp)"
    except OSError as e:
        return f"cannot inspect root: {e}"
    return None


def path_refusal(raw: str, extra_roots: list[str] = ()) -> str | None:
    """None if a registered path may be deleted, else why not. Uses the resolved location (symlinks followed for the
    check; the link itself is what gets removed). extra_roots: the run's own declared roots (validated again here)."""
    if not raw or not raw.startswith("/"):
        return "not an absolute path"
    roots = [Path(r) for r in extra_roots if root_refusal(r, declaring=False) is None]
    p = Path(os.path.realpath(raw))
    lex = Path(os.path.normpath(raw))
    for cand in {p, lex}:
        s = str(cand)
        if ".secrets" in cand.parts or "secrets" in cand.parts:
            return "secrets"
        if QA_RUN_RE.match(s) or any(_under(cand, r) and cand != r for r in roots):
            continue
        for d in DENY_PATHS:
            if cand == d or _under(cand, d):
                return f"protected path {d}"
        if _under(cand, ASTRO) and len(cand.relative_to(ASTRO).parts) >= 1 and REPO_NAME_RE.match(cand.relative_to(ASTRO).parts[0]):
            return "repo/worktree"
        if cand.name in TMP_DENY_NAMES:
            return "system socket dir"
    if _in_git_tree(p):
        return "inside a git work tree"
    s = str(p)
    if QA_RUN_RE.match(s):
        return None
    if any(_under(p, r) and p != r and _under(lex, r) for r in roots):
        return None
    for r in ALLOW_ROOTS:
        if _under(p, r) and p != r:
            return None
    for r in ALLOW_DEEP_ROOTS:
        if _under(p, r) and len(p.relative_to(r).parts) >= 2:
            return None
    return "outside the test allowlist"


def email_refusal(email: str) -> str | None:
    e = (email or "").strip().lower()
    if e in PROTECTED_EMAILS:
        return "protected account"
    if not EMAIL_RE.match(e):
        return "not an @example.com test account"
    return None


def project_refusal(project: str) -> str | None:
    if project == LIVE_PROJECT:
        return "live compose project"
    if not PROJECT_RE.match(project or ""):
        return "compose project name not in the test allowlist (sptest, sptest-*, tc-*)"
    return None


def container_refusal(name: str, labels: dict | None = None) -> str | None:
    if not name or PROTECTED_CONTAINER_RE.match(name):
        return "live container name"
    labels = labels or {}
    if labels.get("com.docker.compose.project") == LIVE_PROJECT and name.startswith(LIVE_PROJECT):
        return "live compose container"
    return None


def stack_refusal(stack_id: str, manifest: dict | None, live: bool = True) -> str | None:
    """The id rules protect Justin's data on the LIVE stack; live=False only for a positively throwaway target."""
    if not live:
        return None
    if stack_id in PROTECTED_STACK_IDS:
        return "protected stack"
    if manifest is not None:
        if manifest.get("party_id") in PROTECTED_PARTY_IDS:
            return "stack of a protected party"
        if any(str(u) in {str(x) for x in PROTECTED_USER_IDS} for u in (manifest.get("members") or {})):
            return "stack with a protected member"
    return None


def proc_refusal(cmdline: str, match: str) -> str | None:
    if not cmdline:
        return "process gone"
    if match and match not in cmdline:
        return "pid reused (command line no longer matches)"
    if PROTECTED_PROC_RE.search(cmdline):
        return "protected process (live api port 8741)"
    for m in PROTECTED_PROC_MARKERS:
        if m in cmdline:
            return f"protected process ({m.strip()})"
    return None


# ---------------------------------------------------------------- small helpers
def sh(cmd: list[str], timeout: float = 120, input_: str | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input_)
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(cmd, 124, e.stdout or "", f"timeout after {timeout}s")


def docker(*args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    return sh(["sudo", "-n", "docker", *args], timeout=timeout)


def http(method: str, url: str, timeout: float = 180) -> tuple[int, str]:
    req = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(400).decode("utf8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(400).decode("utf8", "replace")
    except Exception as e:  # refused, timeout
        return -1, str(e)


def proc_start(pid: int) -> str | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except Exception:
        return None


def proc_cmd(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf8", "replace").strip()
    except Exception:
        return ""


def proc_children(pid: int) -> list[int]:
    out = []
    for t in Path(f"/proc/{pid}/task").glob("*") if Path(f"/proc/{pid}/task").exists() else []:
        try:
            out += [int(x) for x in (t / "children").read_text().split()]
        except Exception:
            pass
    return out


def owner_alive(head: dict) -> bool:
    pid = head.get("owner_pid")
    start = head.get("owner_start")
    # a missing start time is dead: proc_start(exited) is also None, so a None==None match
    # would otherwise keep the registry "alive" forever and shield other runs' dirs
    return bool(pid) and start is not None and proc_start(int(pid)) == start


def api_local(api: str | None) -> str:
    a = (api or LIVE_API).rstrip("/")
    try:
        tunnel = (ASTRO / "tunnel_url.txt").read_text().strip().rstrip("/")
    except OSError:
        tunnel = ""
    if "trycloudflare.com" in a or (tunnel and a == tunnel) or a in ("http://localhost:8741", "http://0.0.0.0:8741"):
        return LIVE_API  # admin calls are box-local only
    return a


def api_defaults(api: str) -> dict:
    if api == LIVE_API:
        return {"db": f"docker:{LIVE_DB}", "data_dir": str(LIVE_DATA), "isolated": False}
    if api == SPTEST_API:
        return {"db": "docker:sptest-db-test-1", "data_dir": str(ASTRO / "testapi-data"), "isolated": True}
    return {"db": None, "data_dir": None, "isolated": False}


LIVE_DB_HOST_PORTS = {5433}  # repo-db-1 publishes 5433 on the host
LIVE_PROC_RE = re.compile(r"(?<!\d)8741(?!\d)")
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def _listener_pid(port: int) -> int | None:
    r = sh(["sudo", "-n", "ss", "-ltnpH", f"sport = :{int(port)}"], 15)
    m = re.search(r"pid=(\d+)", r.stdout or "")
    return int(m.group(1)) if m else None


def _port_listening(port: int) -> bool | None:
    r = sh(["ss", "-ltnH", f"sport = :{int(port)}"], 15)
    if r.returncode != 0:
        return None
    return bool(r.stdout.strip())


def _sudo_read(path: str) -> bytes | None:
    r = subprocess.run(["sudo", "-n", "cat", path], capture_output=True, timeout=15)
    return r.stdout if r.returncode == 0 else None


def _container_by_ip(ip: str) -> str | None:
    ids = docker("ps", "-q", timeout=30).stdout.split()
    if not ids:
        return None
    r = docker("inspect", "-f", "{{.Name}} {{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}", *ids, timeout=30)
    for line in r.stdout.splitlines():
        parts = line.split()
        if ip in parts[1:]:
            return parts[0].lstrip("/")
    return None


def _container_is_live(name: str) -> str | None:
    """Why a container is (or may be) live; None only when positively not part of the live stack."""
    if not name:
        return "unknown container"
    if PROTECTED_CONTAINER_RE.match(name):
        return f"live container {name}"
    labels = container_labels(name)
    if labels is None:
        return f"cannot inspect container {name}"
    if labels.get("com.docker.compose.project") == LIVE_PROJECT and labels.get("com.docker.compose.service") in {"api", "worker", "db", "minio"}:
        return f"live compose service container {name}"
    r = docker("inspect", "-f", "{{json .HostConfig.PortBindings}}|{{range .Mounts}}{{.Source}} {{end}}", name, timeout=20)
    binds, _, mounts = r.stdout.partition("|")
    if any(f'"HostPort":"{p}"' in binds for p in LIVE_DB_HOST_PORTS) or '"HostPort":"8741"' in binds:
        return f"container {name} publishes a live port"
    for m in mounts.split():
        if os.path.realpath(m) == str(ASTRO / "data") or _under(Path(os.path.realpath(m)), ASTRO / "data"):
            return f"container {name} mounts live data"
    return None


def _process_is_live(pid: int) -> str | None:
    """Why the process serving a port is (or may be) live; None only when positively a throwaway server."""
    cmd = proc_cmd(pid) or (_sudo_read(f"/proc/{pid}/cmdline") or b"").replace(b"\0", b" ").decode("utf8", "replace")
    if not cmd:
        return f"cannot read pid {pid}"
    if "docker-proxy" in cmd:
        m = re.search(r"-container-ip\s+(\S+)", cmd)
        name = _container_by_ip(m.group(1)) if m else None
        return _container_is_live(name) if name else "docker-proxy for an unknown container"
    if LIVE_PROC_RE.search(cmd):
        return f"process {pid} mentions port 8741 ({cmd[:60]})"
    env = _sudo_read(f"/proc/{pid}/environ")
    if env is None:
        return f"cannot read the environment of pid {pid}"
    envd = dict(x.split("=", 1) for x in env.decode("utf8", "replace").split("\0") if "=" in x)
    dburl = envd.get("DATABASE_URL", "")
    if any(f":{p}/" in dburl for p in LIVE_DB_HOST_PORTS) or "repo-db" in dburl or "@db:" in dburl:
        return f"pid {pid} uses the live database"
    data = envd.get("DATA_DIR", "/tmp/stacktogether")
    # the process's own view of its data dir (works for host and --network host container processes)
    for sid in PROTECTED_STACK_IDS:
        if sh(["sudo", "-n", "test", "-e", f"/proc/{pid}/root{data}/stacks/{sid}"], 10).returncode == 0:
            return f"pid {pid} serves Justin's stack {sid}"
    if _under(Path(os.path.realpath(data)), ASTRO / "data"):
        return f"pid {pid} DATA_DIR is the live data dir"
    return None


def api_live_reason(api: str) -> str | None:
    a = api_local(api)
    if a == LIVE_API:
        return "live api (8741 / tunnel)"
    u = urllib.parse.urlparse(a)
    if u.hostname not in LOOPBACK or not u.port:
        return f"non-loopback api {a}"
    if u.port == 8741:
        return "live api port"
    pid = _listener_pid(u.port)
    if pid is None:
        return None if _port_listening(u.port) is False else f"cannot identify the server on port {u.port}"
    return _process_is_live(pid)


def db_live_reason(db: str | None) -> str | None:
    if not db:
        return "no db registered"
    if db.startswith("docker:"):
        name = db[7:]
        if name == LIVE_DB:
            return "live db container"
        if container_labels(name) is None:  # container gone -> nothing live behind it
            return None if docker("info", timeout=20).returncode == 0 else "docker unavailable"
        return _container_is_live(name)
    if db.startswith("pg:"):
        try:
            _, host, port = db.split(":", 2)
            port_i = int(port)
        except ValueError:
            return f"unparsable db {db}"
        if host not in LOOPBACK:
            return f"non-loopback db {db}"
        if port_i in LIVE_DB_HOST_PORTS:
            return "live db port"
        pid = _listener_pid(port_i)
        if pid is None:
            return None if _port_listening(port_i) is False else f"cannot identify the server on port {port_i}"
        cmd = proc_cmd(pid) or (_sudo_read(f"/proc/{pid}/cmdline") or b"").replace(b"\0", b" ").decode("utf8", "replace")
        if "docker-proxy" in cmd:
            return _process_is_live(pid)
        m = re.search(r"-D\s+(\S+)", cmd)
        if not m:
            return f"cannot see the data dir of the postgres on port {port_i}"
        dd = Path(os.path.realpath(m.group(1)))
        if _under(dd, ASTRO / "data") or dd == ASTRO / "data":
            return "postgres serving the live data dir"
        return None
    return f"unknown db spec {db}"


def target_live_reason(api: str, db: str | None, data_dir: str | None) -> str | None:
    """None only when api, db and data dir are all positively NOT live. Any doubt -> a reason (treated as live)."""
    if data_dir:
        dd = Path(os.path.realpath(data_dir))
        if dd == ASTRO / "data" or _under(dd, ASTRO / "data"):
            return "live data dir"
        for sid in PROTECTED_STACK_IDS:
            if (dd / "stacks" / sid).exists():
                return f"data dir holds Justin's stack {sid}"
    return api_live_reason(api) or db_live_reason(db)


def psql(db: str | None, sql: str) -> list[str] | None:
    """Read-only lookups. db = 'docker:<container>' or 'pg:<host>:<port>'. None if unreachable."""
    if not db:
        return None
    if db.startswith("docker:"):
        r = sh(["sudo", "-n", "docker", "exec", db[7:], "psql", "-U", "stack", "-d", "stacktogether", "-tAc", sql], 30)
    elif db.startswith("pg:"):
        _, host, port = db.split(":", 2)
        r = sh(["psql", "-h", host, "-p", port, "-U", "stack", "-d", "stacktogether", "-tAc", sql], 30)
    else:
        return None
    if r.returncode != 0:
        return None
    return [x for x in r.stdout.splitlines() if x.strip()]


def read_manifest(d: Path) -> dict | None:
    m = d / "manifest.json"
    try:
        return json.loads(m.read_text())
    except PermissionError:
        r = sh(["sudo", "-n", "cat", str(m)], 20)
        try:
            return json.loads(r.stdout)
        except Exception:
            return None
    except Exception:
        return None


def rm_path(p: str, contents_only: bool = False) -> None:
    targets = [p]
    if contents_only:
        try:
            targets = [os.path.join(p, x) for x in os.listdir(p)]
        except PermissionError:
            r = sh(["sudo", "-n", "ls", "-A", p], 20)
            targets = [os.path.join(p, x) for x in r.stdout.split()]
        except FileNotFoundError:
            return
    for t in targets:
        if not os.path.lexists(t):
            continue
        try:
            if os.path.isdir(t) and not os.path.islink(t):
                shutil.rmtree(t)
            else:
                os.unlink(t)
        except Exception:
            sh(["sudo", "-n", "rm", "-rf", "--one-file-system", "--", t], 300)


def path_leftover(p: str, contents_only: bool) -> bool:
    if contents_only:
        if not os.path.exists(p):
            return False
        try:
            return bool(os.listdir(p))
        except PermissionError:
            return bool(sh(["sudo", "-n", "ls", "-A", p], 20).stdout.strip())
    return os.path.lexists(p) or bool(sh(["sudo", "-n", "test", "-e", p], 10).returncode == 0)


# ---------------------------------------------------------------- registry


def _overlap(a: str, b: str) -> bool:
    ra, rb = Path(os.path.realpath(a)), Path(os.path.realpath(b))
    return ra == rb or _under(ra, rb) or _under(rb, ra)


def open_registries(exclude: Path | None = None) -> list[tuple[Path, dict, list[dict]]]:
    out = []
    for r in sorted(RUNS.glob("*.jsonl")):
        if exclude is not None and r.resolve() == exclude.resolve():
            continue
        try:
            head, items = load(r)
        except Exception:
            continue
        out.append((r, head, items))
    return out


def _claims(head: dict, items: list[dict]) -> tuple[list[str], set[str], set[str]]:
    paths = list(head.get("dirs") or []) + [it.get("path", "") for it in items if it["kind"] == "path"]
    return ([p for p in paths if p], {it.get("name") for it in items if it["kind"] == "container"},
            {it.get("project") for it in items if it["kind"] == "compose"})


def write_marker(path: str, head: dict) -> None:
    try:
        if os.path.isdir(path) and os.access(path, os.W_OK):
            Path(path, MARKER).write_text(json.dumps({"id": head.get("id"), "started": head.get("started")}))
    except OSError:
        pass


def other_run_claim(ctx: dict | None, kind: str, value: str) -> str | None:
    """A reason to leave an item alone: a LIVE run, or a run that started AFTER this one, claims it (or a path
    overlapping it), or the dir's ownership marker names a newer run. That run cleans it itself."""
    if not ctx:
        return None
    me, started = ctx["reg"], ctx["head"].get("started", 0)
    for r, head, items in open_registries(me):
        alive = owner_alive(head)
        if not (alive or head.get("started", 0) > started):
            continue
        paths, names, projects = _claims(head, items)
        hit = (kind == "path" and any(_overlap(value, p) for p in paths)) or (kind == "container" and value in names) \
            or (kind == "compose" and value in projects)
        if hit:
            return f"claimed by {'live' if alive else 'newer'} run {head.get('id')}"
    if kind == "path":
        try:
            m = json.loads(Path(value, MARKER).read_text())
            if m.get("id") != ctx["head"].get("id") and float(m.get("started") or 0) > started:
                return f"ownership marker says it belongs to newer run {m.get('id')}"
        except (OSError, ValueError):
            pass
    return None


def reclaim_for(dirs: list[str], names: list[str] = ()) -> list[dict]:
    """Before a new run starts: finish every DEAD-owner registry that claims a path overlapping the new run's dirs
    (or one of its container names), so a stale registry can never later wipe the new run's data."""
    done = []
    for r, head, items in open_registries():
        if owner_alive(head):
            continue
        paths, cnames, _ = _claims(head, items)
        if any(_overlap(d, p) for d in dirs for p in paths) or (set(names) & cnames):
            done.append(finish(r, "reclaim-before-new-run", note="dead run's registry shared dirs/containers with a new run"))
    return done


def new_registry(label: str, owner: int, dirs: list[str] = (), names: list[str] = (), allow_roots: list[str] = ()) -> Path:
    RUNS.mkdir(parents=True, exist_ok=True)
    dirs = [os.path.abspath(d) for d in dirs]
    start = proc_start(owner)
    if start is None:
        raise SystemExit(f"testclean: refusing to register owner pid {owner}: not running (no start time)")
    for r in allow_roots:
        why = root_refusal(r)
        if why:
            raise SystemExit(f"testclean: refusing allowlist root {r!r}: {why}")
    if dirs or names:
        reclaim_for(dirs, list(names))
    rid = f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{re.sub(r'[^A-Za-z0-9_.-]', '_', label)[:40]}-{uuid.uuid4().hex[:6]}"
    reg = RUNS / f"{rid}.jsonl"
    head = {"kind": "run", "id": rid, "label": label, "owner_pid": owner, "owner_start": start,
            "owner_cmd": proc_cmd(owner)[:200], "started": time.time(), "dirs": dirs,
            "allow_roots": [os.path.normpath(r) for r in allow_roots]}
    reg.write_text(json.dumps(head) + "\n")
    for d in dirs:
        write_marker(d, head)
    return reg


def add_item(reg: Path, kind: str, item: dict) -> None:
    item = {"kind": kind, **item, "t": time.time()}
    with open(reg, "a") as f:
        f.write(json.dumps(item) + "\n")
    if kind == "path" and item.get("path"):
        try:
            head = load(reg)[0]
            if path_refusal(item["path"], head.get("allow_roots") or []) is None:
                write_marker(item["path"], head)
        except Exception:
            pass


def load(reg: Path) -> tuple[dict, list[dict]]:
    lines = [json.loads(x) for x in reg.read_text().splitlines() if x.strip()]
    head = lines[0] if lines and lines[0].get("kind") == "run" else {"kind": "run", "id": reg.stem}
    return head, [x for x in lines if x.get("kind") != "run"]


# ---------------------------------------------------------------- cleaners
class Result:
    def __init__(self) -> None:
        self.actions: list[str] = []
        self.refused: list[str] = []
        self.leftovers: list[str] = []

    def act(self, s: str) -> None:
        self.actions.append(s)

    def refuse(self, s: str) -> None:
        self.refused.append(s)
        log(f"REFUSED {s}")

    def left(self, s: str) -> None:
        self.leftovers.append(s)


def target_gone(api: str, db: str | None, data_dir: str | None, registered_paths: list[str]) -> str | None:
    """A verified description when a NON-live account target no longer exists at all (api port closed, db container
    or port gone, data dir gone or about to be removed by this registry); None otherwise."""
    u = urllib.parse.urlparse(api_local(api))
    if u.hostname not in LOOPBACK or not u.port or u.port == 8741 or _port_listening(u.port) is not False:
        return None
    if not db:
        return None
    if db.startswith("docker:"):
        if container_labels(db[7:]) is not None or docker("info", timeout=20).returncode != 0:
            return None
        db_note = f"container {db[7:]} does not exist"
    elif db.startswith("pg:"):
        try:
            port = int(db.split(":", 2)[2])
        except ValueError:
            return None
        if _port_listening(port) is not False:
            return None
        db_note = f"nothing listens on db port {port}"
    else:
        return None
    if data_dir:
        dd = os.path.realpath(data_dir)
        covered = any(dd == os.path.realpath(p) or _under(Path(dd), Path(os.path.realpath(p))) for p in registered_paths)
        if os.path.exists(dd) and not covered:
            return None
        dd_note = f"data dir {'gone' if not os.path.exists(dd) else 'removed by this registry'}"
    else:
        dd_note = "no data dir registered"
    return f"api port {u.port} closed, {db_note}, {dd_note}"


def clean_accounts(items: list[dict], res: Result, isolated_projects: set[str], registered_paths: list[str] | None = None) -> None:
    by_api: dict[str, list[dict]] = {}
    for it in items:
        by_api.setdefault(api_local(it.get("api")), []).append(it)
    for api, its in by_api.items():
        d = api_defaults(api)
        db = its[0].get("db") or d["db"]
        data_dir = its[0].get("data_dir") or d["data_dir"]
        isolated = bool(its[0].get("isolated", d["isolated"]))
        live_why = target_live_reason(api, db, data_dir)
        live = live_why is not None
        res.act(f"{api}: {'LIVE or not provably throwaway (' + live_why + '): user 4 / party 3 / fc32ed885bdb guards on' if live else 'throwaway target (api, db, data dir positively not live): id guards off, @example.com rule still on'}")
        health = http("GET", api + "/api/health", 10)[0]
        if health == -1 and not live:
            gone = target_gone(api, db, data_dir, registered_paths or [])
            if gone:
                for it in its:
                    res.act(f"account {(it.get('email') or '').lower()}: target gone ({gone}); nothing left to delete")
                continue
        if health != 200 and isolated and ("sptest" in isolated_projects or its[0].get("project") in isolated_projects):
            res.act(f"{api} is down; its accounts live in a disposable DB that compose down -v removes")
            continue
        deleted_users: set[str] = set()
        deleted_parties: set[int] = set()
        spool_files: list[str] = []
        for it in its:
            email = (it.get("email") or "").strip().lower()
            why = email_refusal(email)
            if why:
                res.refuse(f"account {email!r}: {why}")
                continue
            q = psql(db, f"select id from users where lower(email)='{email}'")
            uid = it.get("user_id") or (int(q[0]) if q else None)
            if uid is None and q is not None:
                res.act(f"account {email}: not in DB (already gone)")
                continue
            if uid is None:
                res.left(f"account {email}: no user id and DB {db} unreachable")
                continue
            if live and int(uid) in PROTECTED_USER_IDS:
                res.refuse(f"account {email}: user id {uid} is protected")
                continue
            parties = {int(x) for x in it.get("party_ids") or []}
            parties |= {int(x) for x in (psql(db, f"select id from parties where host_user_id={int(uid)}") or [])}
            for pid in sorted(parties):
                if live and pid in PROTECTED_PARTY_IDS:
                    res.refuse(f"party {pid}: protected")
                    continue
                st, body = http("DELETE", f"{api}/api/admin/parties/{pid}?confirm_host_email={urllib.parse.quote(email)}")
                if st in (200, 404):
                    deleted_parties.add(pid)
                    res.act(f"party {pid} ({email}) -> {st} {body[:120]}")
                else:
                    hint = ""
                    if not live and st == 409 and "is protected" in (body or ""):
                        hint = (" (throwaway target: start the api with ADMIN_PROTECTED_PARTIES= "
                                "so party ids in a fresh DB are not protected)")
                    res.left(f"party {pid} ({email}): {st} {body[:160]}{hint}")
            for x in psql(db, f"select id from uploads where user_id={int(uid)}") or []:
                spool_files.append(f"upload-{int(x)}.part")
            for x in psql(db, f"select id from subs where user_id={int(uid)}") or []:
                spool_files.append(f"sub-{int(x)}.fits")
            st, body = http("DELETE", f"{api}/api/admin/users/{int(uid)}?confirm_email={urllib.parse.quote(email)}")
            if st in (200, 404):
                deleted_users.add(str(uid))
                res.act(f"user {uid} {email} -> {st} {body[:160]}")
            else:
                res.left(f"user {uid} {email}: {st} {body[:160]}")
            q2 = psql(db, f"select count(*) from users where lower(email)='{email}'")
            if q2 and q2[0] != "0":
                res.left(f"user row {email} still present")
        # engine stacks on disk that belonged only to what we just deleted
        if data_dir:
            root = Path(data_dir) / "stacks"
            dirs = []
            try:
                dirs = [x for x in root.iterdir() if x.is_dir()]
            except Exception:
                pass
            for sd in dirs:
                man = read_manifest(sd)
                if man is None:
                    continue
                members = {str(k) for k in (man.get("members") or {})}
                pid = man.get("party_id")
                mine = (pid is not None and pid in deleted_parties) or (pid is None and members and members <= deleted_users)
                if not mine:
                    continue
                why = stack_refusal(sd.name, man, live)
                if why:
                    res.refuse(f"stack {sd.name}: {why}")
                    continue
                if sd.exists():
                    st, body = http("DELETE", f"{api}/api/admin/stacks/{sd.name}?refuse_party=0")
                    res.act(f"stack {sd.name} -> {st} {body[:120]}")
                if sd.exists():
                    res.left(f"stack dir {sd} still present")
            spool = Path(data_dir) / "spool"
            for name in spool_files:
                if not re.match(r"^(upload-\d+\.part|sub-\d+\.fits)$", name):
                    continue
                f = spool / name
                if os.path.lexists(f) or sh(["sudo", "-n", "test", "-e", str(f)], 10).returncode == 0:
                    sh(["sudo", "-n", "rm", "-f", "--", str(f)], 30)
                    res.act(f"spool file {f}")
                    if sh(["sudo", "-n", "test", "-e", str(f)], 10).returncode == 0:
                        res.left(f"spool file {f}")


def _self_and_ancestors() -> set[int]:
    out, p = set(), os.getpid()
    while p > 1 and p not in out:
        out.add(p)
        try:
            p = int(Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    out.add(1)
    return out


def kill_tree(pid: int, match: str, res: Result, start: str | None = None) -> None:
    protected = _self_and_ancestors()  # never signal the cleaner itself or whatever is running it (e.g. the trap's shell)
    if pid in protected:
        res.act(f"pid {pid}: is the cleaner or one of its ancestors (left alone)")
        return
    cmd = proc_cmd(pid)
    if not cmd:
        res.act(f"pid {pid}: already gone")
        return
    if start and proc_start(pid) != str(start):
        res.act(f"pid {pid}: original process gone (pid reused by {cmd[:60]!r}; left alone)")
        return
    why = proc_refusal(cmd, "" if start else match)
    if why:
        res.refuse(f"pid {pid} ({cmd[:80]}): {why}")
        return
    tree, stack = [], [pid]
    while stack:
        p = stack.pop()
        tree.append(p)
        stack += proc_children(p)
    for p in reversed(tree):
        c = proc_cmd(p)
        if p in protected or (p != pid and proc_refusal(c, "") is not None):
            continue
        try:
            os.kill(p, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except PermissionError:
            sh(["sudo", "-n", "kill", "-TERM", str(p)], 10)
    for _ in range(50):
        if not any(proc_cmd(p) for p in tree):
            break
        time.sleep(0.1)
    for p in tree:
        if proc_cmd(p) and proc_refusal(proc_cmd(p), "") is None:
            try:
                os.kill(p, signal.SIGKILL)
            except Exception:
                sh(["sudo", "-n", "kill", "-KILL", str(p)], 10)
    time.sleep(0.2)
    def _live(p: int) -> bool:
        try:
            return Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except Exception:
            return False
    alive = [p for p in tree if _live(p)]
    res.act(f"pid {pid} tree {tree} ({cmd[:60]}) stopped")
    if alive:
        res.left(f"processes still alive: {alive}")


def container_labels(name: str) -> dict | None:
    r = docker("inspect", "-f", "{{json .Config.Labels}}", name, timeout=20)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout.strip()) or {}
    except Exception:
        return {}


def clean_container(name: str, res: Result, ctx: dict | None = None) -> None:
    claim = other_run_claim(ctx, "container", name)
    if claim:
        res.act(f"container {name}: left alone, {claim}")
        if container_labels(name) is not None:
            res.left(f"container {name}: left alone, {claim}")
        return
    labels = container_labels(name)
    if labels is None:
        res.act(f"container {name}: not present")
        return
    why = container_refusal(name, labels)
    if why:
        res.refuse(f"container {name}: {why}")
        return
    r = docker("rm", "-f", "-v", name, timeout=60)
    res.act(f"container {name} removed (rc {r.returncode})")
    if container_labels(name) is not None:
        res.left(f"container {name}")


def clean_compose(it: dict, res: Result, ctx: dict | None = None) -> None:
    proj = it.get("project", "")
    claim = other_run_claim(ctx, "compose", proj)
    if claim:
        res.act(f"compose {proj}: left alone, {claim}")
        lab = f"label=com.docker.compose.project={proj}"
        still = (docker("ps", "-aq", "--filter", lab, timeout=30).stdout.split()
                 or docker("volume", "ls", "-q", "--filter", lab, timeout=30).stdout.split()
                 or docker("network", "ls", "-q", "--filter", lab, timeout=30).stdout.split())
        if still:
            res.left(f"compose {proj}: left alone, {claim}")
        return
    why = project_refusal(proj)
    if why:
        res.refuse(f"compose {proj!r}: {why}")
        return
    env = [f"{k}={v}" for k, v in (it.get("env") or {}).items() if re.match(r"^[A-Z_][A-Z0-9_]*$", k)]
    files = [f for f in it.get("files") or [] if os.path.exists(f)]
    if files:
        cmd = ["sudo", "-n", "env", *env, "docker", "compose", "-p", proj]
        for f in files:
            cmd += ["-f", f]
        r = sh(cmd + ["down", "-v", "--remove-orphans", "-t", "10"], 300)
        res.act(f"compose -p {proj} down -v (rc {r.returncode})")
    # by label too (works without the compose files, and catches anything 'down' missed)
    lab = f"label=com.docker.compose.project={proj}"
    ids = docker("ps", "-aq", "--filter", lab, timeout=30).stdout.split()
    for cid in ids:
        name = docker("inspect", "-f", "{{.Name}}", cid, timeout=20).stdout.strip().lstrip("/")
        if container_refusal(name, {"com.docker.compose.project": proj}) is None:
            docker("rm", "-f", "-v", cid, timeout=60)
    for vol in docker("volume", "ls", "-q", "--filter", lab, timeout=30).stdout.split():
        docker("volume", "rm", "-f", vol, timeout=60)
    for net in docker("network", "ls", "-q", "--filter", lab, timeout=30).stdout.split():
        docker("network", "rm", net, timeout=60)
    left = [docker("ps", "-aq", "--filter", lab).stdout.split(), docker("volume", "ls", "-q", "--filter", lab).stdout.split(),
            docker("network", "ls", "-q", "--filter", lab).stdout.split()]
    if any(left):
        res.left(f"compose {proj}: containers/volumes/networks {left}")


def _postmaster_pids(root: str, depth: int = 2) -> list[tuple[str, Path]]:
    """(pgdata dir, postmaster.pid) pairs at root or up to `depth` levels below it."""
    out = []
    base = Path(root)
    if not base.is_dir():
        return out
    for d, dirs, files in os.walk(base):
        rel = Path(d).relative_to(base).parts
        if len(rel) >= depth:
            dirs[:] = []
        if "postmaster.pid" in files:
            out.append((d, Path(d) / "postmaster.pid"))
    return out


def stop_postmasters(root: str, res: Result, pg_ctl: str | None = None) -> bool:
    """Before a pgdata dir is deleted: a running postmaster that verifiably serves it is stopped
    (pg_ctl -D <dir> stop -m fast, else SIGTERM to that pid). False = a live postmaster remains: do not delete."""
    ok = True
    for pgdata, pidfile in _postmaster_pids(root):
        try:
            lines = pidfile.read_text().splitlines()
            pid, served = int(lines[0]), lines[1].strip()
        except Exception:
            lines = (_sudo_read(str(pidfile)) or b"").decode("utf8", "replace").splitlines()
            try:
                pid, served = int(lines[0]), lines[1].strip()
            except Exception:
                continue  # unreadable/empty pid file: no postmaster can be confirmed; treated as stale
        cmd = proc_cmd(pid) or (_sudo_read(f"/proc/{pid}/cmdline") or b"").replace(b"\0", b" ").decode("utf8", "replace")
        if not cmd or not re.search(r"(^|/)(postgres|postmaster)\b", cmd):
            res.act(f"pgdata {pgdata}: stale postmaster.pid (pid {pid} is not a running postgres)")
            continue
        cwd = os.path.realpath(f"/proc/{pid}/cwd") if os.access(f"/proc/{pid}/cwd", os.R_OK) else \
            sh(["sudo", "-n", "readlink", "-f", f"/proc/{pid}/cwd"], 10).stdout.strip()
        mine = os.path.realpath(pgdata)
        if os.path.realpath(served) != mine or cwd != mine:
            res.left(f"pgdata {pgdata}: LIVE postmaster pid {pid} not verifiably serving this dir (serves {served}); "
                     "stop it (or its container) first; not deleted")
            ok = False
            continue
        exe_dir = os.path.dirname(os.path.realpath(f"/proc/{pid}/exe")) if os.access(f"/proc/{pid}/exe", os.R_OK) else ""
        cands = [c for c in (pg_ctl, os.path.join(exe_dir, "pg_ctl") if exe_dir else None, shutil.which("pg_ctl")) if c and os.access(c, os.X_OK)]
        stopped = False
        if cands:
            r = sh([cands[0], "-D", pgdata, "stop", "-m", "fast", "-w", "-t", "30"], 60)
            stopped = r.returncode == 0
            res.act(f"pgdata {pgdata}: pg_ctl stop -m fast (rc {r.returncode})")
        if not stopped and proc_start(pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except PermissionError:
                sh(["sudo", "-n", "kill", "-TERM", str(pid)], 10)
            except ProcessLookupError:
                pass
            res.act(f"pgdata {pgdata}: SIGTERM to verified postmaster pid {pid}")
        for _ in range(300):
            if not proc_cmd(pid) and not os.path.exists(f"/proc/{pid}"):
                break
            time.sleep(0.1)
        if os.path.exists(f"/proc/{pid}") and proc_cmd(pid):
            res.left(f"pgdata {pgdata}: postmaster pid {pid} still running; not deleted")
            ok = False
        else:
            res.act(f"pgdata {pgdata}: postmaster pid {pid} stopped")
    return ok


def clean_path(it: dict, res: Result, ctx: dict | None = None) -> None:
    p = it.get("path", "")
    contents = bool(it.get("contents_only"))
    claim = other_run_claim(ctx, "path", p)
    if claim:
        res.act(f"path {p}: left alone, {claim}")
        if path_leftover(p, contents):
            res.left(f"path {p}: left alone, {claim}")
        return
    # contents_only (e.g. a bind-mounted data dir that must stay as a mount point): every child must pass the guard
    roots = (ctx or {}).get("head", {}).get("allow_roots") or []
    why = path_refusal(os.path.join(p, "x"), roots) if contents else path_refusal(p, roots)
    if why:
        res.refuse(f"path {p!r}: {why}")
        return
    if not path_leftover(p, contents):
        res.act(f"path {p}: already clean")
        return
    if not stop_postmasters(p, res, it.get("pg_ctl")):
        return  # never delete a pgdata dir under a running postmaster
    rm_path(p, contents)
    if path_leftover(p, contents):
        res.left(f"path {p}{' (contents)' if contents else ''}")
    else:
        res.act(f"path {p}{' contents' if contents else ''} removed")



def resolve_gone_accounts(items: list[dict], res: Result, registered_paths: list[str] | None = None) -> None:
    """After path removal in the same finish: a throwaway target that is now fully gone is no longer a leftover
    (a party the api could not delete is gone with its db/data dir). Live targets are never 'gone'."""
    if not items or not res.leftovers:
        return
    by_api: dict[str, list[dict]] = {}
    for it in items:
        by_api.setdefault(api_local(it.get("api")), []).append(it)
    for api, its in by_api.items():
        d = api_defaults(api)
        db = its[0].get("db") or d["db"]
        data_dir = its[0].get("data_dir") or d["data_dir"]
        if target_live_reason(api, db, data_dir) is not None:
            continue
        gone = target_gone(api, db, data_dir, registered_paths or [])
        if not gone:
            continue
        emails = {(it.get("email") or "").lower() for it in its if (it.get("email") or "").strip()}
        data_real = os.path.realpath(data_dir) if data_dir else None
        kept = []
        for left in res.leftovers:
            drop = any(e in left.lower() for e in emails) or (data_real is not None and data_real in left)
            if drop:
                res.act(f"{left}: target now gone ({gone})")
            else:
                kept.append(left)
        res.leftovers[:] = kept


def finish(reg: Path, reason: str = "finish", note: str | None = None) -> dict:
    with open(reg, "a+") as lockf:
        try:
            fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"id": reg.stem, "ok": False, "skipped": "another cleaner holds the lock"}
        head, items = load(reg)
        ctx = {"reg": reg, "head": head}
        res = Result()
        t0 = time.time()
        projects = {it.get("project") for it in items if it["kind"] == "compose"}
        paths = [it.get("path", "") for it in items if it["kind"] == "path" and path_refusal(it.get("path", ""), head.get("allow_roots") or []) is None]
        clean_accounts([it for it in items if it["kind"] == "account"], res, projects, paths)
        for it in items:
            if it["kind"] == "pid":
                kill_tree(int(it["pid"]), it.get("match", ""), res, it.get("start"))
        for it in items:
            if it["kind"] == "container":
                clean_container(it.get("name", ""), res, ctx)
        for it in items:
            if it["kind"] == "compose":
                clean_compose(it, res, ctx)
        for it in items:
            if it["kind"] == "path":
                clean_path(it, res, ctx)
        resolve_gone_accounts([it for it in items if it["kind"] == "account"], res, paths)
        unknown = [it["kind"] for it in items if it["kind"] not in {"account", "pid", "container", "compose", "path"}]
        for k in unknown:
            res.refuse(f"unknown item kind {k!r}")
        out = {"id": head.get("id", reg.stem), "label": head.get("label"), "reason": reason, "items": len(items),
               "ok": not res.leftovers, "actions": res.actions, "refused": res.refused, "leftovers": res.leftovers,
               "seconds": round(time.time() - t0, 1), "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if note:
            out["note"] = note
        DONE.mkdir(parents=True, exist_ok=True)
        (DONE / f"{out['id']}.json").write_text(json.dumps(out, indent=1))
        for old in sorted(DONE.glob("*.json"))[:-200]:  # keep the last 200 small result files
            old.unlink(missing_ok=True)
        if not res.leftovers:
            reg.unlink(missing_ok=True)
        log(f"testclean {reason} {out['id']}: items={len(items)} actions={len(res.actions)} refused={len(res.refused)} "
            f"leftovers={len(res.leftovers)}")
        return out


# ---------------------------------------------------------------- sweep / measure
def claimed_emails() -> set[str]:
    out = set()
    for reg in RUNS.glob("*.jsonl"):
        try:
            head, items = load(reg)
        except Exception:
            continue
        if owner_alive(head):
            out |= {(it.get("email") or "").lower() for it in items if it["kind"] == "account"}
    return out


def stale_live_accounts(hours: float) -> list[str]:
    rows = psql(f"docker:{LIVE_DB}", "select lower(email) from users where lower(email) like '%@example.com' and "
                f"created_at < now() - interval '{float(hours)} hours'") or []
    claimed = claimed_emails()
    return [e for e in rows if email_refusal(e) is None and e not in claimed]


def sweep(dry: bool, stale_hours: float) -> dict:
    RUNS.mkdir(parents=True, exist_ok=True)
    report = {"finished": [], "in_progress": [], "stale_live_accounts": [], "unclaimed_report_only": []}
    for reg in sorted(RUNS.glob("*.jsonl")):
        try:
            head, items = load(reg)
        except Exception as e:
            report["finished"].append({"id": reg.stem, "error": f"unreadable: {e}"})
            continue
        if owner_alive(head):
            report["in_progress"].append(head.get("id"))
            continue
        if dry:
            report["finished"].append({"id": head.get("id"), "would_clean": len(items)})
        else:
            report["finished"].append(finish(reg, "sweep"))
    if stale_hours > 0:
        stale = stale_live_accounts(stale_hours)
        report["stale_live_accounts"] = stale
        if stale and not dry:
            tmp = new_registry("sweep-stale-live", os.getpid())
            for e in stale:
                add_item(tmp, "account", {"email": e, "api": LIVE_API})
            report["finished"].append(finish(tmp, "sweep-stale-live"))
    # report only: things that look like test leftovers but no registry owns them (never deleted automatically)
    claimed_projects, claimed_containers = set(), set()
    for reg in RUNS.glob("*.jsonl"):
        try:
            its = load(reg)[1]
        except Exception:
            continue
        claimed_projects |= {it.get("project") for it in its if it["kind"] == "compose"}
        claimed_containers |= {it.get("name") for it in its if it["kind"] == "container"}
    for name in docker("ps", "-a", "--format", "{{.Names}}", timeout=30).stdout.split():
        if name in claimed_containers:
            continue
        if (name.startswith("sptest-") and "sptest" not in claimed_projects) or name.startswith(("sp-pytest-", "sp-probe-", "tc-")):
            report["unclaimed_report_only"].append(f"container {name}")
    try:
        if any(os.scandir(ASTRO / "testapi-data")) and "sptest" not in claimed_projects:
            report["unclaimed_report_only"].append(f"{ASTRO / 'testapi-data'} not empty")
    except (FileNotFoundError, PermissionError):
        pass
    log(f"testclean sweep{' (dry run)' if dry else ''}: finished={len(report['finished'])} in_progress={len(report['in_progress'])} "
        f"stale_live={len(report['stale_live_accounts'])} unclaimed={len(report['unclaimed_report_only'])}")
    return report


def du(p: str) -> int:
    r = sh(["sudo", "-n", "nice", "-n", "19", "ionice", "-c3", "du", "-sxb", p], 600)
    try:
        return int(r.stdout.split()[0])
    except Exception:
        return 0


def measure() -> dict:
    """Read-only. Lists what a one-time cleanup of EXISTING test leftovers would remove. Deletes nothing."""
    out: dict = {"live_db_example_users": psql(f"docker:{LIVE_DB}", "select id||' '||email from users where lower(email) like '%@example.com'"),
                 "live_db_example_parties": psql(f"docker:{LIVE_DB}", "select p.id||' '||p.name from parties p join users u on u.id=p.host_user_id where lower(u.email) like '%@example.com'"),
                 "live_minio_bucket_files": sh(["sudo", "-n", "find", str(ASTRO / "data/minio/stacktogether"), "-type", "f"], 30).stdout.count("\n"),
                 "live_stack_dirs": sorted(x.name for x in (LIVE_DATA / "stacks").iterdir() if x.is_dir()) if (LIVE_DATA / "stacks").exists() else [],
                 "registries_open": [r.name for r in RUNS.glob("*.jsonl")],
                 "containers": docker("ps", "-a", "--format", "{{.Names}} {{.Status}}").stdout.splitlines(),
                 "sizes": {}}
    for p in [ASTRO / "testapi-data", *sorted((ASTRO / "mem").glob("*/work")), *sorted(Path("/tmp").glob("pytest-of-*")),
              *sorted(Path("/tmp").glob("sp-*"))]:
        out["sizes"][str(p)] = du(str(p))
    return out


# ---------------------------------------------------------------- cli
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("new"); a.add_argument("--label", default="run"); a.add_argument("--owner", type=int, default=os.getppid())
    a.add_argument("--dirs", nargs="*", default=[]); a.add_argument("--names", nargs="*", default=[])
    a.add_argument("--allow-root", action="append", default=[], help="extra allowlist root for this run only (restricted)")
    a = sub.add_parser("add"); a.add_argument("reg"); a.add_argument("kind"); a.add_argument("kv", nargs="*"); a.add_argument("--json")
    a = sub.add_parser("finish"); a.add_argument("reg"); a.add_argument("--quiet", action="store_true"); a.add_argument("--note")
    a = sub.add_parser("sweep"); a.add_argument("--dry-run", action="store_true"); a.add_argument("--stale-live-hours", type=float, default=12.0)
    sub.add_parser("measure")
    a = sub.add_parser("check"); a.add_argument("what", choices=["path", "email", "project", "container", "stack", "api", "db", "root"]); a.add_argument("value")
    ns = ap.parse_args()
    if ns.cmd == "new":
        print(new_registry(ns.label, ns.owner, ns.dirs, ns.names, ns.allow_root))
    elif ns.cmd == "add":
        item = json.loads(ns.json) if ns.json else {}
        for kv in ns.kv:
            k, _, v = kv.partition("=")
            item[k] = json.loads(v) if v[:1] in "[{" or v in ("true", "false") or (v.isdigit() and k != "start") else v
        if ns.kind == "pid" and "pid" in item and "start" not in item:
            item["start"] = proc_start(int(item["pid"]))  # identity = (pid, start time); survives exec, not pid reuse
        if ns.kind == "path" and "path" in item:
            item["path"] = os.path.abspath(item["path"])
        add_item(Path(ns.reg), ns.kind, item)
    elif ns.cmd == "finish":
        reg = Path(ns.reg)
        if not reg.exists():
            print(json.dumps({"id": reg.stem, "ok": True, "note": "registry already finished"}))
            return 0
        out = finish(reg, note=ns.note)
        if not ns.quiet:
            print(json.dumps(out, indent=1))
        return 0 if out.get("ok") else 3
    elif ns.cmd == "sweep":
        print(json.dumps(sweep(ns.dry_run, ns.stale_live_hours), indent=1))
    elif ns.cmd == "measure":
        print(json.dumps(measure(), indent=1))
    elif ns.cmd == "check":
        fn = {"path": path_refusal, "email": email_refusal, "project": project_refusal,
              "container": lambda v: container_refusal(v, container_labels(v)), "stack": lambda v: stack_refusal(v, None),
              "api": api_live_reason, "db": db_live_reason, "root": root_refusal}[ns.what]
        why = fn(ns.value)
        print("REFUSE: " + why if why else "allowed")
        return 1 if why else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
