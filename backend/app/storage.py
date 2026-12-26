from __future__ import annotations
from .engine.atomic_io import atomic_replace

import os
import time
from pathlib import Path

from .config import get_settings, require_s3_credentials

_client = None


def _s3_modules():
    """Import boto3 only when object storage is actually configured.

    Host mode on the desktop uses local files. Importing boto3 at module load
    crashed the Mac app when the runtime did not ship that package.
    """
    import boto3
    from botocore.client import Config
    from botocore.exceptions import ClientError

    return boto3, Config, ClientError


def client():
    global _client
    if _client is None:
        settings = get_settings()
        require_s3_credentials(settings)
        boto3, Config, _ClientError = _s3_modules()
        _client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            config=Config(
                s3={"addressing_style": "path"},
                signature_version="s3v4",
                connect_timeout=3,
                read_timeout=20,
                retries={"max_attempts": 2},
            ),
        )
    return _client


def _use_local() -> bool:
    if os.environ.get("STORAGE_BACKEND", "").lower() == "local":
        return True
    try:
        return get_settings().storage_backend == "local"
    except Exception:
        return False


def _local_file(key: str) -> Path:
    """Map a storage key onto <data_dir>/objects. Refuse escape via .., absolute paths or symlinks."""
    if not isinstance(key, str) or not key or "\\" in key or key.startswith("/"):
        raise ValueError("invalid storage key")
    parts = Path(key).parts
    if any(part in {"..", ""} for part in parts):
        raise ValueError("invalid storage key")
    root = (get_settings().data_dir / "objects").resolve()
    root.mkdir(parents=True, exist_ok=True)
    cursor = root
    for part in parts:
        cursor = cursor / part
        if cursor.is_symlink():
            resolved = cursor.resolve()
            if resolved != root and root not in resolved.parents:
                raise ValueError("invalid storage key")
    dest = (root / key).resolve()
    if dest != root and root not in dest.parents:
        raise ValueError("invalid storage key")
    return dest


def ensure_bucket() -> None:
    if _use_local():
        (get_settings().data_dir / "objects").mkdir(parents=True, exist_ok=True)
        return
    settings = get_settings()
    _boto3, _Config, ClientError = _s3_modules()
    last_error = None
    for _ in range(40):
        try:
            client().head_bucket(Bucket=settings.s3_bucket)
            return
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"404", "NoSuchBucket", "NotFound"}:
                client().create_bucket(Bucket=settings.s3_bucket)
                return
            last_error = exc
        except Exception as exc:  # MinIO may still be booting
            last_error = exc
        time.sleep(0.5)
    raise RuntimeError(f"object storage is not ready: {last_error}")


def put_bytes(key: str, data: bytes, content_type: str) -> None:
    if _use_local():
        dest = _local_file(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".tmp")
        tmp.write_bytes(data)
        atomic_replace(tmp, dest)
        return
    client().put_object(Bucket=get_settings().s3_bucket, Key=key, Body=data, ContentType=content_type)


def get_bytes(key: str) -> bytes:
    if _use_local():
        return _local_file(key).read_bytes()
    body = client().get_object(Bucket=get_settings().s3_bucket, Key=key)["Body"]
    return body.read()


def delete_key(key: str) -> None:
    if _use_local():
        path = _local_file(key)
        if path.is_file() and not path.is_symlink():
            path.unlink()
        return
    client().delete_object(Bucket=get_settings().s3_bucket, Key=key)
