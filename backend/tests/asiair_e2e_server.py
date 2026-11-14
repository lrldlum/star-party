"""Engine API for the phone-side ASIAIR end-to-end test (mobile/test/asiair.e2e.test.ts).

Same router the real server mounts (app/engine_routes.py); only sign-in is
replaced by an `x-test-user` header, exactly like tests/test_stack_api.py.

    STACKS_DIR=/tmp/x PYTHONPATH=backend python backend/tests/asiair_e2e_server.py 8799
"""
from __future__ import annotations

import sys

import uvicorn
from fastapi import FastAPI, HTTPException, Request

from app import engine_routes


def _who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": uid.title()}


app = FastAPI()
app.include_router(engine_routes.router)
app.dependency_overrides[engine_routes.current_member] = _who


@app.get("/api/health")
def health():
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8799, log_level="warning")
