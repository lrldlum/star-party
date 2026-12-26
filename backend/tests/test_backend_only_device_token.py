"""A cloud image ships backend/ only. A device token must not import host."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def test_a_device_token_resolves_without_the_host_package(tmp_path: Path):
    database = tmp_path / "cloud.sqlite"
    data = tmp_path / "data"
    script = textwrap.dedent(
        """
        import os, sys
        from datetime import datetime, timedelta, timezone
        os.environ["DATABASE_URL"] = "sqlite:///" + sys.argv[1]
        os.environ["DATA_DIR"] = sys.argv[2]
        os.environ["JWT_SECRET"] = "unit-test-secret-0123456789abcdef"
        os.environ.pop("HOST_MODE", None)
        sys.path = [p for p in sys.path if os.path.basename(p) != "host" and "/host/" not in p.replace("\\\\", "/")]
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.db import init_db, session
        from app.engine_routes import router
        from app.models import Device, User
        from app.security import hash_token
        init_db()
        token = "laptop-token"
        with session() as db:
            user = User(email="bridge@example.com", password_hash="!", display_name="Bridge", share_consent=True)
            db.add(user)
            db.flush()
            db.add(Device(
                user_id=user.id,
                name="laptop",
                token_hash=hash_token(token),
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            ))
            db.commit()
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        response = client.post(
            "/api/stacks/abc123abc123/subs",
            headers={"Authorization": "Bearer " + token},
            files={"file": ("a.fits", b"not-really", "application/octet-stream")},
        )
        text = response.text
        if response.status_code == 500 or "No module named" in text and "host" in text:
            raise SystemExit("device token imported host: " + str(response.status_code) + " " + text)
        print("ok", response.status_code)
        """
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND)
    env.pop("HOST_MODE", None)
    completed = subprocess.run(
        [sys.executable, "-c", script, str(database), str(data)],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    assert "ok" in completed.stdout
