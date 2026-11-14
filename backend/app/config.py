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

    @property
    def index_dir(self) -> Path:
        return Path(os.environ.get("INDEX_DIR", str(self.data_dir / "indexes")))

    @property
    def spool_dir(self) -> Path:
        return self.data_dir / "spool"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"


@lru_cache
def get_settings() -> Settings:
    data = Path(os.environ.get("DATA_DIR", "/tmp/stacktogether"))
    return Settings(
        database_url=os.environ.get(
            "DATABASE_URL",
            "postgresql+psycopg://stack:stack@127.0.0.1:5432/stacktogether",
        ),
        s3_endpoint=os.environ.get("S3_ENDPOINT", "http://127.0.0.1:9000"),
        s3_access_key=os.environ.get("S3_ACCESS_KEY", "stack"),
        s3_secret_key=os.environ.get("S3_SECRET_KEY", "stackstack12"),
        s3_bucket=os.environ.get("S3_BUCKET", "stacktogether"),
        s3_region=os.environ.get("S3_REGION", "us-east-1"),
        data_dir=data,
        jwt_secret=os.environ.get("JWT_SECRET", "dev-only-change-me"),
        retention_days=int(os.environ.get("RETENTION_DAYS", "14")),
        stack_debounce_sec=float(os.environ.get("STACK_DEBOUNCE_SEC", "6")),
        stack_max_edge=int(os.environ.get("STACK_MAX_EDGE", "1600")),
        public_base_url=os.environ.get("PUBLIC_BASE_URL", "http://127.0.0.1:8741").rstrip("/"),
        simbad_enabled=os.environ.get("SIMBAD_ENABLED", "1") == "1",
    )
