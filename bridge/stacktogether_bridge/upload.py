from __future__ import annotations

import hashlib
from pathlib import Path

import httpx

from .config import already_uploaded, remember


def upload_bytes(client: httpx.Client, filename: str, data: bytes) -> dict:
    digest = hashlib.sha256(data).hexdigest()
    if already_uploaded(digest):
        return {"deduped": True, "local": True, "sha256": digest}
    started = client.post("/api/uploads", json={"filename": filename, "size": len(data), "sha256": digest})
    started.raise_for_status()
    body = started.json()
    if body.get("deduped"):
        remember(digest)
        return body
    offset = int(body.get("offset") or 0)
    upload_id = body["id"]
    while offset < len(data):
        chunk = data[offset : offset + 1024 * 1024]
        response = client.put(
            f"/api/uploads/{upload_id}",
            content=chunk,
            headers={"Upload-Offset": str(offset)},
        )
        response.raise_for_status()
        offset = int(response.json()["offset"])
    finished = client.post(f"/api/uploads/{upload_id}/complete")
    finished.raise_for_status()
    remember(digest)
    return finished.json()


def upload_path(client: httpx.Client, path: Path) -> dict:
    return upload_bytes(client, path.name, path.read_bytes())
