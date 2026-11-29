"""secrets.json: host_key and jwt_secret. Never logged."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

FORBIDDEN_JWT_SECRET = "dev-only-change-me"


class SecretError(RuntimeError):
    pass


def assert_host_jwt_secret(secret: str) -> None:
    """Host mode refuses the shared development default."""
    if os.environ.get("HOST_MODE") == "1" and secret == FORBIDDEN_JWT_SECRET:
        raise SecretError(
            "Host mode refuses the default JWT secret. "
            "A random jwt_secret is stored in secrets.json."
        )


def load_or_create_secrets(path: Path) -> dict:
    path = Path(path)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {
            "host_key": secrets.token_urlsafe(32),
            "jwt_secret": secrets.token_urlsafe(32),
        }
        _write_private(path, data)
    host_key = str(data.get("host_key") or "")
    jwt_secret = str(data.get("jwt_secret") or "")
    if not host_key or not jwt_secret:
        raise SecretError("secrets.json must contain host_key and jwt_secret.")
    assert_host_jwt_secret(jwt_secret)
    return {"host_key": host_key, "jwt_secret": jwt_secret}


def _write_private(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
