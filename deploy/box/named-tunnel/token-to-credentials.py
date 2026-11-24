#!/usr/bin/env python3
"""Turn a Cloudflare Tunnel token (dashboard "remotely managed" tunnel) into a credentials JSON for config.yml.

Usage: token-to-credentials.py <token-file> <out-credentials.json>
Reads the token from a FILE (never argv/env, so it never lands in ps or shell history), writes the JSON with mode 0600
and prints only the tunnel UUID. A token is base64 JSON {"a": account_tag, "t": tunnel_id, "s": tunnel_secret}.
"""
import base64, json, os, sys, uuid

def convert(token: str) -> dict:
    raw = token.strip()
    raw += "=" * (-len(raw) % 4)
    d = json.loads(base64.urlsafe_b64decode(raw))  # accepts both standard (+/) and url-safe (-_) alphabets
    for k in ("a", "t", "s"):
        if not isinstance(d.get(k), str) or not d[k]:
            raise ValueError(f"token missing field {k!r}")
    uuid.UUID(d["t"])
    return {"AccountTag": d["a"], "TunnelID": d["t"], "TunnelSecret": d["s"]}

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    creds = convert(open(sys.argv[1]).read())
    fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(creds, fh)
    os.chmod(sys.argv[2], 0o600)
    print(creds["TunnelID"])
