"""HTTP helper for the mock. Responses are returned, never printed with credentials."""

from __future__ import annotations

import importlib.util
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

WEB = Path(__file__).resolve().parents[1]


def load_server():
    path = WEB / "mock" / "server.py"
    name = "host_web_mock_server"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def call(
    base: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    cookie: str | None = None,
) -> tuple[int, Any, bytes]:
    data = None
    headers: dict[str, str] = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = f"sp_host={cookie}"
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as err:
        return err.code, err.headers, err.read()


def as_json(raw: bytes) -> Any:
    return json.loads(raw.decode("utf-8"))


def sign_in(mock: Any) -> str:
    status, headers, raw = call(mock.base, "POST", "/host/api/session", {"key": mock.fixture_key})
    if status != 200:
        raise AssertionError("session request failed")
    payload = as_json(raw)
    if payload.get("ok") is not True:
        raise AssertionError("session payload was not ok")
    cookie = headers["Set-Cookie"]
    for flag in ("HttpOnly", "SameSite=Strict", "Path=/host", "Max-Age=43200"):
        if flag not in cookie:
            raise AssertionError("session cookie is missing a required flag")
    name, value = cookie.split(";", 1)[0].split("=", 1)
    if name != "sp_host" or not value or value == mock.fixture_key:
        raise AssertionError("session cookie did not replace the host key")
    return value
