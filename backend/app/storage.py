from __future__ import annotations

import time

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from .config import get_settings

_client = None


def client():
    global _client
    if _client is None:
        settings = get_settings()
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


def ensure_bucket() -> None:
    settings = get_settings()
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
    client().put_object(Bucket=get_settings().s3_bucket, Key=key, Body=data, ContentType=content_type)


def get_bytes(key: str) -> bytes:
    body = client().get_object(Bucket=get_settings().s3_bucket, Key=key)["Body"]
    return body.read()


def delete_key(key: str) -> None:
    client().delete_object(Bucket=get_settings().s3_bucket, Key=key)
