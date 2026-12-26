"""Local desktop hosting must import storage without boto3 installed."""

from __future__ import annotations

import ast
from pathlib import Path

STORAGE = Path(__file__).resolve().parents[1] / "app" / "storage.py"


def test_storage_does_not_import_boto3_at_module_load() -> None:
    tree = ast.parse(STORAGE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Import):
            assert all(alias.name != "boto3" and not alias.name.startswith("botocore") for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.module not in {"boto3", "botocore", "botocore.client", "botocore.exceptions"}


def test_local_storage_round_trip_without_s3(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-not-the-default")
    from app.config import get_settings

    get_settings.cache_clear()
    from app.storage import get_bytes, put_bytes

    put_bytes("rigs/a.jpg", b"photo", "image/jpeg")
    assert get_bytes("rigs/a.jpg") == b"photo"
