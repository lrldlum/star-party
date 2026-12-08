#!/usr/bin/env python3
"""GPU stacking check through the iPhone app's API path (mobile/src/api.ts, asiair/rn/controller.ts, asiair/streamUpload.ts).

Two throwaway accounts: HOST creates the party (the Tonight "start a party" call); PHONE signs up/logs in, joins the party and
its stack and uploads lights with the resumable raw-bytes protocol the app always uses (never multipart; mobile/src/api.ts:201):
  POST /api/auth/signup, POST /api/auth/login               -> {token}; every call sends  Authorization: Bearer <token>
  POST /api/parties {target:{name}, voting:false}            (host); host also POST /api/stacks {name, party_id} (phase 2: host/co-host only)
  POST /api/parties/{id}/join                                (phone: startUploadJob)
  GET  /api/stacks?party_id={id}  (POST /api/stacks {name, party_id} if none)   (usePartyStack)
  POST /api/stacks/{sid}/join {rig_id:null}
  POST /api/stacks/{sid}/subs/stream {upload_id, filename, size, rig:"asiair", frame_type:"light", restart:false, job_id}
       -> {token, offset};  PUT /api/stacks/{sid}/subs/stream/{token}  body=raw bytes (<=4 MiB), header Upload-Offset: <n>
       (409 + {offset} = resume);  POST /api/stacks/{sid}/subs/stream/{token}/complete
Prints one JSON line with the ids to clean up. Needs only httpx (present in the api image).
"""
import argparse, glob, hashlib, json, os, sys, time, uuid
import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="https://app.polaroystarparty.com")
ap.add_argument("--frames", required=True, help="dir with real-size light FITS files")
ap.add_argument("--n", type=int, default=4)
ap.add_argument("--wait", type=int, default=900)
a = ap.parse_args()
B = a.base.rstrip("/"); MAX_PUT = 4 * 1024 * 1024
stamp = int(time.time()); pw = "Gp-" + uuid.uuid4().hex[:10]
cli = httpx.Client(base_url=B, timeout=120)

def call(tok, method, path, **kw):
    h = {"Authorization": f"Bearer {tok}"} if tok else {}
    h.update(kw.pop("headers", {}))
    r = cli.request(method, path, headers=h, **kw)
    try: body = r.json()
    except Exception: body = {}
    return r.status_code, body

def account(tag):
    email = f"gpuqa-{tag}-{stamp}@example.com"
    s, _ = call(None, "POST", "/api/auth/signup", json={"email": email, "password": pw, "display_name": f"GPU QA {tag}", "share_consent": True})
    s2, b = call(None, "POST", "/api/auth/login", json={"email": email, "password": pw})
    assert s == 200 and s2 == 200, (tag, s, s2, b)
    return email, b["token"]

out = {"base": B}
host_email, host_tok = account("host"); phone_email, tok = account("phone")
out.update(host_email=host_email, phone_email=phone_email)
s, b = call(host_tok, "POST", "/api/parties", json={"target": {"name": "IC 342"}, "voting": False})
pid = (b.get("party") or b).get("id"); out["party_id"] = pid; assert s == 200, (s, b)
print("party", pid, flush=True)
s, _ = call(tok, "POST", f"/api/parties/{pid}/join"); print("phone join party", s, flush=True); assert s == 200
# Phase 2 rule: only the host / a co-host can open the party's stack (the host's app does usePartyStack first).
s, hs = call(host_tok, "POST", "/api/stacks", json={"name": "GPU QA stack", "party_id": int(pid)}); print("host creates stack", s, flush=True)
s, b = call(tok, "GET", f"/api/stacks?party_id={pid}"); print("list stacks", s, json.dumps(b)[:300], flush=True); stack = (b.get("stacks") or [None])[0]
if not stack:
    s, stack = call(tok, "POST", "/api/stacks", json={"name": "GPU QA stack", "party_id": int(pid)}); print("create stack", s, json.dumps(stack)[:300], flush=True)
    stack = stack.get("stack", stack)
sid = stack["id"]; out["stack_id"] = sid
s, _ = call(tok, "POST", f"/api/stacks/{sid}/join", json={"rig_id": None}); print("join stack", s, flush=True); assert s == 200
files = sorted(glob.glob(os.path.join(a.frames, "*.fit*")))[: a.n]; assert files, "no frames"
job = uuid.uuid4().hex[:12]; t0 = time.time(); out["frames"] = []
for i, p in enumerate(files, 1):
    size = os.path.getsize(p); name = f"Light_IC 342_240.0s_Bin1_2600MC_gain100_gpuqa_{i:04d}.fit"
    uid = uuid.uuid4().hex
    s, st = call(tok, "POST", f"/api/stacks/{sid}/subs/stream", json={"upload_id": uid, "filename": name, "size": size, "rig": "asiair", "frame_type": "light", "restart": False, "job_id": job})
    assert s == 200 and st.get("token"), (s, st)
    token, off = st["token"], int(st.get("offset") or 0)
    with open(p, "rb") as fh:
        while off < size:
            fh.seek(off); chunk = fh.read(min(MAX_PUT, size - off))
            s, r = call(tok, "PUT", f"/api/stacks/{sid}/subs/stream/{token}", content=chunk, headers={"Upload-Offset": str(off), "Content-Type": "application/octet-stream"})
            if s == 409 and isinstance(r.get("offset"), int): off = r["offset"]; continue
            assert s == 200, (s, r); off = r["offset"]
    s, r = call(tok, "POST", f"/api/stacks/{sid}/subs/stream/{token}/complete")
    print(f"frame {i}/{len(files)} {size/1e6:.1f} MB complete -> HTTP {s} t={time.time()-t0:.0f}s", flush=True)
    out["frames"].append({"file": os.path.basename(p), "bytes": size, "complete": s})
    assert s in (200, 202), (s, r)
print("uploads done; waiting for the stack to integrate", flush=True)
end = time.time() + a.wait; last = None
while time.time() < end:
    s, b = call(tok, "GET", f"/api/stacks?party_id={pid}")  # the list row carries the accepted-lights count
    row = next((x for x in b.get("stacks", []) if x.get("id") == sid), {})
    acc = int(row.get("accepted") or 0); s2, full = call(tok, "GET", f"/api/stacks/{sid}"); ver = full.get("version"); cur = (ver, acc)
    if cur != last: print(f"  stack version={ver} accepted_subs={acc} t={time.time()-t0:.0f}s", flush=True); last = cur
    if acc >= len(files) and time.time() - t0 > 20: break
    time.sleep(5)
out["version"] = last[0] if last else None; out["accepted"] = last[1] if last else 0; out["seconds"] = round(time.time() - t0)
print("RESULT " + json.dumps(out), flush=True)
