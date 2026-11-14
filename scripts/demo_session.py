"""Upload two simulated rigs and wait until they share one master."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.pipeline.synth import build_demo_directory  # noqa: E402

SERVER = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8741"


def signup(client: httpx.Client, email: str, name: str) -> str:
    response = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "nightsky1", "display_name": name, "share_consent": True},
    )
    if response.status_code == 409:
        response = client.post("/api/auth/login", json={"email": email, "password": "nightsky1"})
    response.raise_for_status()
    return response.json()["token"]


def main() -> None:
    folder = Path("/tmp/stacktogether-demo-fits")
    files = build_demo_directory(folder)
    with httpx.Client(base_url=SERVER, timeout=60) as client:
        token_a = signup(client, "ada@example.com", "Ada at the Newtonian")
        token_b = signup(client, "bao@example.com", "Bao on the refractor")
        for demo in files:
            token = token_a if demo.owner == "a" else token_b
            with demo.path.open("rb") as handle:
                response = client.post(
                    "/api/uploads/file",
                    files={"file": (demo.path.name, handle, "application/fits")},
                    headers={"Authorization": f"Bearer {token}"},
                )
            response.raise_for_status()
            print(demo.path.name, response.json())
        deadline = time.time() + 180
        target = None
        while time.time() < deadline:
            payload = client.get("/api/targets").json()
            if payload["targets"]:
                target = payload["targets"][0]
                if target["accepted_count"] >= 12 and target["master_url"]:
                    break
            time.sleep(2)
        if not target or not target.get("master_url"):
            raise SystemExit(f"master was not ready: {target}")
        detail = client.get(f"/api/targets/{target['id']}").json()
        names = sorted(person["display_name"] for person in detail["contributors"])
        print("TARGET", target["name"], "subs", target["accepted_count"], "rejected", target["rejected_count"])
        print("CONTRIBUTORS", names)
        print("SNR", target["snr"], "version", target["stack_version"])
        if len(names) < 2:
            raise SystemExit("expected both rigs on one target")
        if target["rejected_count"] < 1:
            raise SystemExit("expected the trailed frame to be held out")
        master = client.get(target["master_url"])
        master.raise_for_status()
        out = Path("/tmp/stacktogether-master.fits")
        out.write_bytes(master.content)
        print("MASTER", out, out.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
