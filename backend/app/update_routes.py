"""Serve the desktop update manifest from the live Star Party server."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from .update_manifest import ManifestError, current_manifest, default_manifest_urls

router = APIRouter(tags=["updates"])

_CACHE_HEADERS = {
    "Cache-Control": "public, max-age=60",
    "X-Content-Type-Options": "nosniff",
}


def _payload() -> dict:
    try:
        manifest = current_manifest()
    except ManifestError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if manifest is None:
        raise HTTPException(status_code=404, detail="No desktop update manifest is published.")
    return manifest


@router.get("/api/updates/latest.json")
@router.get("/latest.json")
def latest_manifest():
    return JSONResponse(_payload(), headers=_CACHE_HEADERS)


@router.get("/api/updates/channel")
def update_channel():
    """Where desktop apps should look for the signed manifest. No secrets."""
    return {
        "urls": default_manifest_urls(),
        "schema": 1,
        "platforms": ["windows-x64", "macos-arm64"],
        "publisher": {
            "company": "Polaroy Technologies LLC",
            "copyright": "© 2026 Polaroy Technologies LLC",
            "website": "https://polaroytech.com",
            "email": "info@polaroytech.com",
        },
    }
