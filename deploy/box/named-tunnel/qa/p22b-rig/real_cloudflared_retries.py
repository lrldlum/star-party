#!/usr/bin/env python3
"""Real cloudflared 2026.11.1 against a fake loopback edge that accepts and closes at once (what cloudflared sees on a
200-then-EOF: 'TLS handshake with edge error: EOF'). Throwaway random tunnel id + secret, temp config, temp HOME.
Records every dial per edge port. Never uses the live config/credentials/ports."""
import json, os, re, secrets, socket, subprocess, sys, tempfile, threading, time, uuid
retries = sys.argv[1]            # "default" or a number
dur = float(sys.argv[2])
out = sys.argv[3]
td = tempfile.mkdtemp(prefix="p22b-realcfd-")
def free():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
ports = [free() for _ in range(4)]; mport = free()
tid = str(uuid.uuid4())
cred = os.path.join(td, "cred.json")
json.dump({"AccountTag": secrets.token_hex(16), "TunnelSecret": __import__("base64").b64encode(secrets.token_bytes(32)).decode(), "TunnelID": tid}, open(cred, "w"))
os.chmod(cred, 0o600)
cfg = os.path.join(td, "config.yml")
open(cfg, "w").write(f"tunnel: {tid}\ncredentials-file: {cred}\nmetrics: 127.0.0.1:{mport}\ningress:\n  - service: http_status:404\n")
T0 = time.monotonic(); dials = []; lock = threading.Lock()
def serve(p):
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); srv.bind(("127.0.0.1", p)); srv.listen(16)
    while True:
        c, _ = srv.accept()
        with lock: dials.append((round(time.monotonic() - T0, 2), p))
        c.close()
for p in ports: threading.Thread(target=serve, args=(p,), daemon=True).start()
cmd = ["cloudflared", "tunnel", "--config", cfg] + sum((["--edge", f"127.0.0.1:{p}"] for p in ports), []) + \
      ["--protocol", "http2", "--no-autoupdate", "--no-prechecks", "--loglevel", "debug"]
if retries != "default": cmd += ["--retries", retries]
cmd += ["run"]
log = open(os.path.join(td, "cfd.log"), "w")
env = {"PATH": os.environ["PATH"], "HOME": td}
p = subprocess.Popen(["nice", "-n", "19"] + cmd, env=env, stdout=log, stderr=subprocess.STDOUT, cwd=td)
t_end = time.monotonic() + dur
while time.monotonic() < t_end and p.poll() is None: time.sleep(1)
alive = p.poll() is None
p.terminate()
try: p.wait(10)
except subprocess.TimeoutExpired: p.kill()
log.close()
text = open(os.path.join(td, "cfd.log")).read()
ups = re.findall(r"Retrying connection in up to (\S+)", text)
res = dict(retries=retries, dur=dur, alive_at_end=alive, dials=dials, retry_upto=ups,
           errors=sorted(set(re.findall(r"ERR (.{0,80})", text)))[:8], version=subprocess.run(["cloudflared", "--version"], capture_output=True, text=True).stdout.strip())
json.dump(res, open(out, "w"), indent=1)
open(out + ".log", "w").write(text)
gaps = [round(b[0] - a[0], 2) for a, b in zip(dials, dials[1:])]
print(json.dumps(dict(retries=retries, alive_at_end=alive, n_dials=len(dials), max_gap=max(gaps or [0]), gaps=gaps, upto=sorted(set(ups)))))
import shutil; shutil.rmtree(td)
