from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    s3_endpoint: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str
    s3_region: str
    data_dir: Path
    jwt_secret: str
    retention_days: int
    stack_debounce_sec: float
    stack_max_edge: int
    public_base_url: str
    simbad_enabled: bool
    storage_backend: str = "s3"

    @property
    def index_dir(self) -> Path:
        return Path(os.environ.get("INDEX_DIR", str(self.data_dir / "indexes")))

    @property
    def spool_dir(self) -> Path:
        return self.data_dir / "spool"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"


class ConfigError(RuntimeError):
    """A required setting is missing or unsafe. The message says which and how to fix it."""


# Values that were once published as defaults. They are public, so they are never accepted.
PUBLIC_DEFAULT_SECRETS = frozenset({"dev-only-change-me", "stackstack12"})

_HOW = "Set it in the environment or in .env next to docker-compose.yml (copy .env.example)."


def _jwt_secret() -> str:
    secret = os.environ.get("JWT_SECRET", "").strip()
    if os.environ.get("HOST_MODE") == "1" and (not secret or secret in PUBLIC_DEFAULT_SECRETS):
        raise ConfigError(
            "Host mode refuses the default JWT secret. "
            "A random jwt_secret is stored in secrets.json."
        )
    if not secret:
        raise ConfigError(
            "JWT_SECRET is not set. " + _HOW + " Generate one with: "
            "python -c \"import secrets; print(secrets.token_hex(32))\""
        )
    if secret in PUBLIC_DEFAULT_SECRETS:
        raise ConfigError("JWT_SECRET is a published default and is refused. " + _HOW)
    if (len(secret) < 32 and os.environ.get("STARPARTY_DEV") != "1"
            and os.environ.get("HOST_MODE") != "1"):
        raise ConfigError(
            "JWT_SECRET must be at least 32 characters. " + _HOW
            + " Local development may set STARPARTY_DEV=1."
        )
    return secret


def require_database_url(url: str) -> str:
    if not url:
        raise ConfigError(
            "DATABASE_URL is not set. " + _HOW
            + " Example: postgresql+psycopg://stack:<password>@db:5432/stacktogether"
        )
    return url


def require_s3_credentials(settings: "Settings") -> None:
    missing = [n for n, v in (("S3_ACCESS_KEY", settings.s3_access_key), ("S3_SECRET_KEY", settings.s3_secret_key)) if not v]
    if missing:
        raise ConfigError(", ".join(missing) + " not set (needed for S3/MinIO storage). " + _HOW)
    if settings.s3_secret_key in PUBLIC_DEFAULT_SECRETS:
        raise ConfigError("S3_SECRET_KEY is a published default and is refused. " + _HOW)


def party_accumulator_enabled() -> bool:
    return os.environ.get("PARTY_ACCUMULATOR_ENABLED", "false").strip().lower() in {"1", "true"}


@lru_cache
def get_settings() -> Settings:
    data = Path(os.environ.get("DATA_DIR", "/tmp/stacktogether"))
    return Settings(
        # No default with a password in it: db.py raises ConfigError if this is empty.
        database_url=os.environ.get("DATABASE_URL", "").strip(),
        s3_endpoint=os.environ.get("S3_ENDPOINT", "http://127.0.0.1:9000"),
        # No default credentials: storage.client() raises ConfigError if these are empty.
        s3_access_key=os.environ.get("S3_ACCESS_KEY", "").strip(),
        s3_secret_key=os.environ.get("S3_SECRET_KEY", "").strip(),
        s3_bucket=os.environ.get("S3_BUCKET", "stacktogether"),
        s3_region=os.environ.get("S3_REGION", "us-east-1"),
        data_dir=data,
        jwt_secret=_jwt_secret(),
        storage_backend=os.environ.get("STORAGE_BACKEND", "s3"),
        retention_days=int(os.environ.get("RETENTION_DAYS", "14")),
        stack_debounce_sec=float(os.environ.get("STACK_DEBOUNCE_SEC", "6")),
        stack_max_edge=int(os.environ.get("STACK_MAX_EDGE", "1600")),
        public_base_url=os.environ.get("PUBLIC_BASE_URL", "http://127.0.0.1:8741").rstrip("/"),
        simbad_enabled=os.environ.get("SIMBAD_ENABLED", "1") == "1",
    )
