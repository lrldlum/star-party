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


def tearDownModule():
    import shutil
    shutil.rmtree(_T, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
