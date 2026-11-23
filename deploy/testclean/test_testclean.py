"""Guard tests for testclean.py: the never-touch list is refused in code. Run: python3 -m unittest -v test_testclean
No live calls: account tests point at a dead port with no DB, so they stop at the guards."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_T = tempfile.mkdtemp(prefix="sp-test.tcunit-")
os.environ["TC_RUNS"] = os.path.join(_T, "runs")
os.environ["TC_LOG"] = os.path.join(_T, "log")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testclean as tc  # noqa: E402

DEAD = "http://127.0.0.1:9"


FAKE_API = r"""
import http.server, json, os, shutil, sys
DATA = os.environ.get("DATA_DIR", "")
LOG = os.environ["FAKE_LOG"]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _ok(self, body):
        b = json.dumps(body).encode(); self.send_response(200); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self._ok({"ok": True, "service": "stacktogether"})
    def do_DELETE(self):
        open(LOG, "a").write(self.path + "\n")
        if os.environ.get("FAKE_PARTY_409") and "/api/admin/parties/" in self.path:
            b = json.dumps({"detail": "party 3 is protected; refusing"}).encode()
            self.send_response(409); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
            return
        if "/api/admin/stacks/" in self.path:
            sid = self.path.split("/api/admin/stacks/")[1].split("?")[0]
            shutil.rmtree(os.path.join(DATA, "stacks", sid), ignore_errors=True)
        self._ok({"deleted": self.path})
s = http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H)
s.serve_forever()
"""


def _free_port():
    import socket
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


def _start_fake_api(env_extra, argv_extra=()):
    port = _free_port()
    log = os.path.join(_T, f"fake-{port}.log")
    env = {"PATH": os.environ["PATH"], "FAKE_LOG": log, **env_extra}
    p = subprocess.Popen([sys.executable, "-c", FAKE_API, str(port), *argv_extra], env=env)
    for _ in range(50):
        if tc._port_listening(port):
            break
        time.sleep(0.1)
    return p, f"http://127.0.0.1:{port}", log


class Guards(unittest.TestCase):
    def test_protected_accounts(self):
        self.assertIsNotNone(tc.email_refusal("justin.l.belanger@gmail.com"))
        self.assertIsNotNone(tc.email_refusal("Justin.L.Belanger@gmail.com"))
        self.assertIsNotNone(tc.email_refusal("someone@gmail.com"))
        self.assertIsNotNone(tc.email_refusal("x@example.com.evil.org"))
        self.assertIsNotNone(tc.email_refusal("x@sub.example.com"))
        self.assertIsNone(tc.email_refusal("upaccept1@example.com"))

    def test_user_4_and_party_3_refused_before_any_delete(self):
        r = tc.Result()
        tc.clean_accounts([{"email": "u4@example.com", "user_id": 4, "api": DEAD}], r, set())
        self.assertTrue(any("user id 4 is protected" in x for x in r.refused), r.refused)
        self.assertFalse(any("DELETE" in a for a in r.actions))
        r = tc.Result()
        tc.clean_accounts([{"email": "u99@example.com", "user_id": 99, "party_ids": [3], "api": DEAD}], r, set())
        self.assertTrue(any("party 3: protected" in x for x in r.refused), r.refused)
        r = tc.Result()
        tc.clean_accounts([{"email": "justin.l.belanger@gmail.com", "user_id": 77, "api": DEAD}], r, set())
        self.assertTrue(any("protected account" in x for x in r.refused), r.refused)

    def test_protected_stacks(self):
        self.assertIsNotNone(tc.stack_refusal("fc32ed885bdb", None))
        self.assertIsNotNone(tc.stack_refusal("aaaaaaaaaaaa", {"party_id": 3, "members": {}}))
        self.assertIsNotNone(tc.stack_refusal("aaaaaaaaaaaa", {"party_id": None, "members": {"4": {}}}))
        self.assertIsNone(tc.stack_refusal("aaaaaaaaaaaa", {"party_id": 50, "members": {"70": {}}}))

    def test_protected_paths(self):
        for p in ["/workspace/astro/backups", "/workspace/astro/backups/auto/x.sql.gz", "/workspace/astro/data",
                  "/workspace/astro/data/spool/stacks/fc32ed885bdb", "/workspace/astro/data/pg", "/workspace/astro/repo",
                  "/workspace/astro/repo/backend", "/workspace/astro/repo-mem", "/workspace/astro/repo-qa3/mobile",
                  "/workspace/astro/design", "/workspace/reviewer/starparty/qa_4e49d0f.md",
                  "/workspace/reviewer/starparty/evidence-4e49d0f-qa", "/workspace/reviewer/starparty/rig",
                  "/home/box/.secrets/expo_token", "/home/box/.secrets/asc", "/tmp", "/workspace/astro/qa",
                  "/workspace/astro/qa3/share", "/workspace/astro", "/", "/workspace", "/tmp/.X11-unix",
                  "/workspace/astro/testapi-data", "relative/path", "/workspace/astro/STATE.md",
                  "/workspace/astro/tmp/../backups/auto"]:
            self.assertIsNotNone(tc.path_refusal(p), p)
        for p in ["/tmp/sp-test.abc", "/workspace/astro/testapi-data/stacks", "/workspace/reviewer/starparty/run-mema",
                  "/workspace/reviewer/starparty/run-mema/data", "/workspace/astro/mem/after/work",
                  "/workspace/astro/bigsim/Autorun/Light/M42/x_0003.fit"]:
            self.assertIsNone(tc.path_refusal(p), p)

    def test_symlink_into_protected_is_refused(self):
        link = os.path.join(_T, "evil")
        os.symlink("/workspace/astro/backups", link)
        self.assertIsNotNone(tc.path_refusal(link))

    def test_live_project_and_containers(self):
        self.assertIsNotNone(tc.project_refusal("repo"))
        self.assertIsNotNone(tc.project_refusal("prod"))
        self.assertIsNone(tc.project_refusal("sptest"))
        for n in ["repo-api-1", "repo-worker-1", "repo-db-1", "repo-minio-1", "repo-asiair-1"]:
            self.assertIsNotNone(tc.container_refusal(n, {"com.docker.compose.project": "repo"}), n)
        self.assertIsNone(tc.container_refusal("sp-pytest-1-2", {}))

    def test_protected_processes(self):
        for c in ["/usr/local/bin/python3.12 /usr/local/bin/uvicorn app.main:app --host 0.0.0.0 --port 8741",
                  "cloudflared tunnel --url http://127.0.0.1:8741 --edge 127.0.0.1:7844", "bash deploy/box/supervisor.sh loop",
                  "python3 /usr/local/bin/cf-edge-forward.py", "/usr/sbin/dockerd --host=unix:///var/run/docker.sock"]:
            self.assertIsNotNone(tc.proc_refusal(c, ""), c)
        self.assertIsNone(tc.proc_refusal("uvicorn app.main:app --port 28741", ""))
        self.assertIsNotNone(tc.proc_refusal("node other.js", "throttle_proxy"))  # pid reused

    def test_finish_removes_only_registered_and_refuses_protected(self):
        d = tempfile.mkdtemp(prefix="sp-test.unit-")
        Path(d, "f.fits").write_bytes(b"x" * 10)
        link = os.path.join(_T, "evil2")
        os.symlink("/workspace/astro/backups", link)
        before = sorted(os.listdir("/workspace/astro/backups"))
        reg = tc.new_registry("unit", os.getpid())
        tc.add_item(reg, "path", {"path": d})
        tc.add_item(reg, "path", {"path": link})
        tc.add_item(reg, "path", {"path": "/workspace/astro/backups", "contents_only": True})
        tc.add_item(reg, "compose", {"project": "repo"})
        tc.add_item(reg, "container", {"name": "repo-api-1"})
        out = tc.finish(reg)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(sorted(os.listdir("/workspace/astro/backups")), before)
        self.assertEqual(len(out["refused"]), 4, out["refused"])
        self.assertTrue(out["ok"])

    def test_sweep_finishes_registry_of_a_killed_owner(self):
        d = tempfile.mkdtemp(prefix="sp-test.orphan-")
        p = subprocess.Popen(["sleep", "60"])
        reg = tc.new_registry("orphan", p.pid)
        tc.add_item(reg, "path", {"path": d})
        self.assertIn(reg.stem, tc.sweep(dry=True, stale_hours=0)["in_progress"])
        self.assertTrue(os.path.exists(d))  # owner alive -> untouched
        p.kill(); p.wait()
        tc.sweep(dry=False, stale_hours=0)
        self.assertFalse(os.path.exists(d))
        self.assertFalse(reg.exists())

    def test_live_targets_are_detected_positively(self):
        self.assertIsNotNone(tc.api_live_reason("http://127.0.0.1:8741"))
        self.assertIsNotNone(tc.api_live_reason("https://whatever.trycloudflare.com"))
        self.assertIsNotNone(tc.api_live_reason("http://10.1.2.3:28741"))
        self.assertIsNotNone(tc.db_live_reason("docker:repo-db-1"))
        self.assertIsNotNone(tc.db_live_reason("pg:127.0.0.1:5433"))
        self.assertIsNotNone(tc.db_live_reason(None))  # doubt -> live
        self.assertIsNotNone(tc.target_live_reason(DEAD, "pg:127.0.0.1:28999", "/workspace/astro/data/spool"))
        # a local server that proxies to 8741, uses the live DB port, or serves the live data dir is live
        for env, argv in (({"DATA_DIR": _T}, ("--target", "http://127.0.0.1:8741")),
                          ({"DATA_DIR": _T, "DATABASE_URL": "postgresql+psycopg://stack@host.docker.internal:5433/x"}, ()),
                          ({"DATA_DIR": "/workspace/astro/data/spool", "DATABASE_URL": "sqlite://"}, ())):
            p, api, _ = _start_fake_api(env, argv)
            try:
                self.assertIsNotNone(tc.api_live_reason(api), (env, argv))
            finally:
                p.kill(); p.wait()

    def test_throwaway_target_is_allowed_and_ids_3_4_are_cleaned(self):
        data = tempfile.mkdtemp(prefix="sp-test.rigdata-")
        sd = Path(data, "stacks", "aaaabbbbcccc")
        sd.mkdir(parents=True)
        (sd / "manifest.json").write_text(json.dumps({"party_id": 3, "members": {"4": {}}}))
        p, api, log = _start_fake_api({"DATA_DIR": data, "DATABASE_URL": "postgresql+psycopg://stack@127.0.0.1:28999/x"})
        try:
            self.assertIsNone(tc.api_live_reason(api))
            item = {"email": "guest4@example.com", "user_id": 4, "party_ids": [3], "api": api,
                    "db": "docker:sp-test-no-such-container", "data_dir": data}
            self.assertIsNone(tc.target_live_reason(api, item["db"], data))
            r = tc.Result()
            tc.clean_accounts([item], r, set())
            self.assertEqual(r.refused, [])
            calls = Path(log).read_text()
            self.assertIn("/api/admin/parties/3?", calls)
            self.assertIn("/api/admin/users/4?", calls)
            self.assertIn("/api/admin/stacks/aaaabbbbcccc", calls)
            self.assertFalse(sd.exists())
            # the same ids against a live db spec are still refused, before any delete
            Path(log).write_text("")
            r = tc.Result()
            tc.clean_accounts([{**item, "db": "pg:127.0.0.1:5433"}], r, set())
            self.assertTrue(any("user id 4 is protected" in x for x in r.refused), r.refused)
            self.assertEqual(Path(log).read_text(), "")
        finally:
            p.kill(); p.wait()
            import shutil
            shutil.rmtree(data, ignore_errors=True)

    def test_throwaway_protected_party_409_hints_at_empty_env(self):
        data = tempfile.mkdtemp(prefix="sp-test.hint409-")
        p, api, _ = _start_fake_api({"DATA_DIR": data, "DATABASE_URL": "postgresql+psycopg://stack@127.0.0.1:28999/x",
                                     "FAKE_PARTY_409": "1"})
        try:
            r = tc.Result()
            tc.clean_accounts([{"email": "p3@example.com", "user_id": 9, "party_ids": [3], "api": api,
                                "db": "docker:sp-test-no-such-container", "data_dir": data}], r, set())
            self.assertTrue(any("is protected" in x and "ADMIN_PROTECTED_PARTIES=" in x for x in r.leftovers), r.leftovers)
            self.assertEqual(r.refused, [])
        finally:
            p.kill(); p.wait()
            import shutil
            shutil.rmtree(data, ignore_errors=True)

    def test_unresolved_account_is_rechecked_after_dirs_are_removed(self):
        # QA T6: a party the api could not delete stays a leftover until the same finish
        # removes the db/data dir and the api is down; then it is gone, no retry needed.
        data = tempfile.mkdtemp(prefix="sp-test.recheck-")
        Path(data, "keep.txt").write_text("x")
        pgport = _free_port()
        p, api, _ = _start_fake_api({"DATA_DIR": data, "DATABASE_URL": f"postgresql+psycopg://stack@127.0.0.1:{pgport}/x",
                                     "FAKE_PARTY_409": "1"})
        try:
            # without path removal / api down, the 409 is a leftover
            r = tc.Result()
            item = {"email": "late@example.com", "user_id": 9, "party_ids": [3], "api": api,
                    "db": f"pg:127.0.0.1:{pgport}", "data_dir": data}
            tc.clean_accounts([item], r, set())
            self.assertTrue(any("party 3" in x for x in r.leftovers), r.leftovers)
            tc.resolve_gone_accounts([item], r, [data])
            self.assertTrue(any("party 3" in x for x in r.leftovers), "api still up, must not count as gone")
            # same finish: kill the api, remove the data dir, then re-check
            reg = tc.new_registry("recheck", os.getpid())
            tc.add_item(reg, "account", item)
            tc.add_item(reg, "pid", {"pid": p.pid, "start": tc.proc_start(p.pid)})
            tc.add_item(reg, "path", {"path": data})
            out = tc.finish(reg)
            self.assertTrue(out["ok"], out)
            self.assertFalse(any("party 3" in x for x in out["leftovers"]), out)
            self.assertTrue(any("target now gone" in a for a in out["actions"]), out["actions"])
            self.assertFalse(os.path.exists(data))
            self.assertIsNotNone(p.wait(timeout=5))
        finally:
            if p.poll() is None:
                p.kill(); p.wait()
            import shutil
            shutil.rmtree(data, ignore_errors=True)

    def test_party_3_refused_when_db_is_live(self):
        r = tc.Result()
        tc.clean_accounts([{"email": "u99@example.com", "user_id": 99, "party_ids": [3], "api": DEAD, "db": "pg:127.0.0.1:5433"}], r, set())
        self.assertTrue(any("party 3: protected" in x for x in r.refused), r.refused)

    def test_vanished_throwaway_target_counts_as_gone_but_live_never_does(self):
        port, pgport = _free_port(), _free_port()
        api = f"http://127.0.0.1:{port}"
        gone_dir = os.path.join(_T, "no-such-data")
        self.assertIsNotNone(tc.target_gone(api, f"pg:127.0.0.1:{pgport}", gone_dir, []))
        self.assertIsNotNone(tc.target_gone(api, "docker:sp-test-no-such-container", None, []))
        reg = tc.new_registry("gone", os.getpid())
        tc.add_item(reg, "account", {"email": "lost@example.com", "user_id": 1, "api": api, "db": f"pg:127.0.0.1:{pgport}", "data_dir": gone_dir})
        out = tc.finish(reg)
        self.assertTrue(out["ok"], out)
        self.assertFalse(reg.exists())
        # never 'gone': the live api / db, a data dir that still exists, a db port that still answers, no db at all
        self.assertIsNone(tc.target_gone("http://127.0.0.1:8741", "docker:sp-test-no-such-container", None, []))
        self.assertIsNone(tc.target_gone(api, None, None, []))
        self.assertIsNone(tc.target_gone(api, f"pg:127.0.0.1:{pgport}", _T, []))
        p, other, _ = _start_fake_api({"DATA_DIR": _T})
        try:
            busy = int(other.rsplit(":", 1)[1])
            self.assertIsNone(tc.target_gone(api, f"pg:127.0.0.1:{busy}", None, []))
            self.assertIsNone(tc.target_gone(other, f"pg:127.0.0.1:{pgport}", None, []))
        finally:
            p.kill(); p.wait()

    def _dead_owner(self):
        p = subprocess.Popen(["sleep", "60"])
        return p

    def test_stale_registry_cannot_wipe_a_newer_runs_data(self):
        lane = tempfile.mkdtemp(prefix="sp-test.lane-")
        data = os.path.join(lane, "data")
        os.makedirs(data)
        Path(data, "old.fits").write_text("old")
        # an old run registers the lane's data dir, then dies without finishing
        p = self._dead_owner()
        old = tc.new_registry("old-run", p.pid)
        tc.add_item(old, "path", {"path": data})
        tc.add_item(old, "container", {"name": "sp-test-lane-container"})
        p.kill(); p.wait()
        # case A: the new run declares its dirs in tc_begin -> the dead registry is finished BEFORE the run starts
        new = tc.new_registry("new-run", os.getpid(), dirs=[data])
        self.assertFalse(old.exists())
        self.assertFalse(os.path.exists(data))
        tc.finish(new)
        # case B: the new run only registers the dir later (no dirs in tc_begin); a sweep of the old registry must
        # leave the new run's data alone, both while the new run is alive and via the ownership marker afterwards
        os.makedirs(data)
        p = self._dead_owner()
        old = tc.new_registry("old-run", p.pid)
        tc.add_item(old, "path", {"path": data})
        p.kill(); p.wait()
        time.sleep(0.01)
        new = tc.new_registry("new-run", os.getpid())
        tc.add_item(new, "path", {"path": data})
        Path(data, "new.fits").write_text("new")
        out = tc.finish(old, "sweep")
        self.assertFalse(out["ok"], out)
        self.assertTrue(old.exists())  # leftovers keep the registry open
        self.assertTrue(Path(data, "new.fits").exists(), out)
        self.assertTrue(any("left alone, claimed by live run" in a for a in out["actions"]), out["actions"])
        self.assertTrue(any("left alone" in x for x in out["leftovers"]), out["leftovers"])
        # the new run's registry vanished (say, deleted by hand); the marker still protects its dir
        p = self._dead_owner()
        old2 = tc.new_registry("old-run", p.pid)
        tc.add_item(old2, "path", {"path": data})
        p.kill(); p.wait()
        Path(data, tc.MARKER).write_text(json.dumps({"id": "future-run", "started": time.time() + 60}))
        new.unlink()
        out = tc.finish(old2, "sweep")
        self.assertFalse(out["ok"], out)
        self.assertTrue(Path(data, "new.fits").exists(), out)
        self.assertTrue(any("ownership marker" in a for a in out["actions"]), out["actions"])
        self.assertTrue(any("left alone" in x for x in out["leftovers"]), out["leftovers"])
        old.unlink(missing_ok=True)
        old2.unlink(missing_ok=True)
        import shutil
        shutil.rmtree(lane, ignore_errors=True)

    def test_running_host_postgres_is_stopped_before_its_pgdata_is_removed(self):
        import glob
        bins = [os.environ.get("TC_PGBIN", "")] + glob.glob("/usr/lib/postgresql/*/bin") + \
            ["/workspace/reviewer/starparty/venv/lib/python3.12/site-packages/pgserver/pginstall/bin"]
        pgbin = next((b for b in bins if b and os.access(os.path.join(b, "initdb"), os.X_OK)), None)
        if not pgbin:
            self.skipTest("no initdb/pg_ctl on this box")
        run = tempfile.mkdtemp(prefix="sp-test.pg-")
        pgdata, port = os.path.join(run, "pgdata"), _free_port()
        subprocess.run([f"{pgbin}/initdb", "-D", pgdata, "-U", "stack", "--auth=trust"], check=True, capture_output=True)
        subprocess.run([f"{pgbin}/pg_ctl", "-D", pgdata, "-l", os.path.join(run, "pg.log"), "-w", "start", "-o",
                        f"-p {port} -k {run} -c listen_addresses=127.0.0.1"], check=True, capture_output=True)
        pid = int(Path(pgdata, "postmaster.pid").read_text().split()[0])
        reg = tc.new_registry("pg", os.getpid())
        tc.add_item(reg, "path", {"path": run})
        out = tc.finish(reg)
        self.assertTrue(out["ok"], out)
        self.assertFalse(os.path.exists(run))
        self.assertFalse(os.path.exists(f"/proc/{pid}") and tc.proc_cmd(pid), "postmaster still running")
        self.assertTrue(any("postmaster pid" in a and "stopped" in a for a in out["actions"]), out["actions"])

    def test_pgdata_under_a_postmaster_that_is_not_verifiably_ours_is_never_deleted(self):
        run = tempfile.mkdtemp(prefix="sp-test.pg2-")
        pgdata = os.path.join(run, "pgdata")
        os.makedirs(pgdata)
        # a live process named 'postgres' whose pid file says it serves another dir (like a container's postmaster)
        fake = subprocess.Popen(["bash", "-c", "exec -a postgres sleep 60"])
        time.sleep(0.2)
        Path(pgdata, "postmaster.pid").write_text(f"{fake.pid}\n/var/lib/postgresql/data\n")
        try:
            reg = tc.new_registry("pg2", os.getpid())
            tc.add_item(reg, "path", {"path": run})
            out = tc.finish(reg)
            self.assertFalse(out["ok"])
            self.assertTrue(os.path.exists(pgdata))
            self.assertIsNone(fake.poll(), "the unverified postmaster must not be signalled")
            reg.unlink()
        finally:
            fake.kill(); fake.wait()
        # once that process is gone the pid file is stale and the dir is removed
        reg = tc.new_registry("pg2b", os.getpid())
        tc.add_item(reg, "path", {"path": run})
        self.assertTrue(tc.finish(reg)["ok"])
        self.assertFalse(os.path.exists(run))

    def test_declared_allowlist_roots_are_restricted(self):
        for r in ["/workspace/reviewer/starparty", "/workspace/reviewer", "/workspace/astro", "/workspace/astro/qa",
                  "/workspace/astro/repo/deploy", "/workspace/astro/data/spool", "/workspace/astro/backups/x", "/tmp",
                  "/home/box/.secrets/x", "/workspace/foo", "relative", "/workspace/astro/testruns"]:
            self.assertIsNotNone(tc.root_refusal(r), r)
        link = os.path.join(_T, "rootlink")
        os.symlink("/workspace/astro/qa", link)
        self.assertIsNotNone(tc.root_refusal(link))
        self.assertIsNone(tc.root_refusal("/workspace/reviewer/starparty/run-lane9"))
        with self.assertRaises(SystemExit):
            tc.new_registry("badroot", os.getpid(), allow_roots=["/workspace/astro/qa"])

    def test_declared_root_lets_a_run_remove_its_own_temp_files_only(self):
        root = tempfile.mkdtemp(prefix="sp-test.rigroot-")
        os.rmdir(root)
        root = root.replace("/tmp/", "/workspace/astro/")  # a fresh dir outside every default root
        try:
            reg = tc.new_registry("rooted", os.getpid(), allow_roots=[root])
            os.makedirs(os.path.join(root, "members"))
            Path(root, "accounts-1.json").write_text("{}")
            Path(root, "members", "a.fits").write_text("x")
            self.assertIsNotNone(tc.path_refusal(os.path.join(root, "accounts-1.json")))  # not without the root
            tc.add_item(reg, "path", {"path": os.path.join(root, "accounts-1.json")})
            tc.add_item(reg, "path", {"path": os.path.join(root, "members")})
            tc.add_item(reg, "path", {"path": "/workspace/astro/qa/STATE.md"})  # outside the root: still refused
            out = tc.finish(reg)
            self.assertTrue(out["ok"], out)
            self.assertEqual(len(out["refused"]), 1, out["refused"])
            self.assertFalse(os.path.exists(os.path.join(root, "members")))
            self.assertTrue(os.path.exists("/workspace/astro/qa/STATE.md"))
        finally:
            import shutil
            shutil.rmtree(root, ignore_errors=True)

    def test_kill_tree_never_signals_the_cleaner_or_its_ancestors(self):
        res = tc.Result()
        for p in [os.getpid(), os.getppid()]:
            tc.kill_tree(p, "", res, start=tc.proc_start(p))
        self.assertEqual(res.leftovers, [], res.leftovers)
        self.assertEqual(res.refused, []); self.assertTrue(all("ancestors (left alone)" in a for a in res.actions), res.actions)
        # a registered parent whose child runs the cleaner: the parent may be killed only if it isn't our ancestor
        child = subprocess.Popen(["sleep", "30"])
        tc.kill_tree(child.pid, "sleep", tc.Result(), start=tc.proc_start(child.pid))
        self.assertIsNotNone(child.wait(timeout=10))


    def test_missing_owner_start_is_dead_new_refuses_exited_pid(self):
        # QA T7: owner_start None must not match proc_start(dead)==None; new refuses a non-running owner.
        self.assertFalse(tc.owner_alive({"owner_pid": os.getpid(), "owner_start": None}))
        self.assertTrue(tc.owner_alive({"owner_pid": os.getpid(), "owner_start": tc.proc_start(os.getpid())}))
        p = subprocess.Popen(["sleep", "60"])
        pid = p.pid
        p.kill(); p.wait()
        self.assertIsNone(tc.proc_start(pid))
        with self.assertRaises(SystemExit) as cm:
            tc.new_registry("zombie", pid)
        self.assertIn("not running", str(cm.exception))
        refused = tempfile.mkdtemp(prefix="sp-test.refusepath-")
        try:
            r = subprocess.run([sys.executable, tc.__file__, "new", "--label", "zombie", "--owner", str(pid),
                                "--dirs", refused],
                               capture_output=True, text=True, env={**os.environ})
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("not running", (r.stderr or "") + (r.stdout or ""))
        finally:
            import shutil
            shutil.rmtree(refused, ignore_errors=True)

        # a hand-written registry with a missing start is reclaimed by tc_begin (new --dirs)
        d = tempfile.mkdtemp(prefix="sp-test.nullstart-")
        Path(d, "x").write_text("x")
        zid = "unit-nullstart-aaaaaa"
        zreg = Path(tc.RUNS, f"{zid}.jsonl")
        zreg.write_text(json.dumps({"kind": "run", "id": zid, "label": "zombie", "owner_pid": pid,
                                    "owner_start": None, "started": time.time() - 5, "dirs": [d]}) + "\n")
        tc.add_item(zreg, "path", {"path": d})
        self.assertFalse(tc.owner_alive(json.loads(zreg.read_text().splitlines()[0])))
        nxt = tc.new_registry("next", os.getpid(), dirs=[d])
        self.assertFalse(zreg.exists(), "dead (null start) registry must be reclaimed, not treated as live")
        self.assertFalse(os.path.exists(d))
        self.assertTrue(tc.finish(nxt)["ok"])

        # if a truly live run claims the dir, left-alone is a leftover (not ok / 0 leftovers)
        d = tempfile.mkdtemp(prefix="sp-test.leftbehind-")
        Path(d, "x").write_text("x")
        p2 = self._dead_owner()
        old = tc.new_registry("old", p2.pid)
        tc.add_item(old, "path", {"path": d})
        p2.kill(); p2.wait()
        live = tc.new_registry("live", os.getpid())
        tc.add_item(live, "path", {"path": d})
        out = tc.finish(old, "sweep")
        self.assertFalse(out["ok"], out)
        self.assertTrue(any("left alone" in x for x in out["leftovers"]), out)
        self.assertTrue(os.path.exists(d))
        self.assertTrue(tc.finish(live)["ok"])
        self.assertFalse(os.path.exists(d))
        # retry: the path is already gone, so left-alone is not a leftover
        out = tc.finish(old, "sweep")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["leftovers"], [])


def tearDownModule():
    import shutil
    shutil.rmtree(_T, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
