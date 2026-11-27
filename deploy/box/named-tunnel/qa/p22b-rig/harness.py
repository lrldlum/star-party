#!/usr/bin/env python3
"""P2-2b rig: QA's cloudflared-model harness (reviewer/starparty/p22b/rig/harness_v2.py), extended by GDL with
--fwd <path>, a model of tunnel-ready-watch.sh (--watch none|old|path, decisions from the REAL script's `decide`,
path checks with the REAL `cf-edge-forward-p22b.py probe` against the fake proxy) and a cloudflared restart model
(fresh process: backoff reset, conn 0 via startFirstTunnel's own loop, conns 1-3 after it registers, 1 s apart).
Original QA docstring follows.
QA off-live repro for P2-2b. Userspace only, 127.0.0.1, ports 287xx.
Fake egress proxy (black-hole schedule) + real forwarder subprocess (old or new file)
+ 4 cloudflared-like connections (15 s dial+handshake deadline, 2/4/8/16/32 s jittered backoff,
taken from cloudflared supervisor/tunnel.go dialTimeout=15s and retry/backoffhandler.go)."""
import argparse, json, os, random, signal, socket, subprocess, sys, threading, time

ap = argparse.ArgumentParser()
ap.add_argument("--fwd", required=True)          # path to a forwarder file
ap.add_argument("--watch", default="none")       # none|old|path
ap.add_argument("--restart-cost", type=float, default=3.0)  # kill + start + first dial of a real cloudflared
ap.add_argument("--phase", type=float, default=-1)  # watch poll phase (s); -1 = seeded random
ap.add_argument("--mode", default="eof")         # eof|200eof|hang
ap.add_argument("--hole", type=float, default=100)
ap.add_argument("--flap", type=float, default=0) # if >0: period half-length; hole = total flap window
ap.add_argument("--pre", type=float, default=8)
ap.add_argument("--post", type=float, default=240)
ap.add_argument("--base", type=int, required=True)
ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--backoff", default="jitter")   # jitter|worst
ap.add_argument("--deadline", type=float, default=15.0)
ap.add_argument("--out", required=True)
ap.add_argument("--env", default="")
ap.add_argument("--retries", type=int, default=5)  # cloudflared --retries             # extra env for forwarder k=v,k=v
a = ap.parse_args()
rnd = random.Random(a.seed)
T0 = time.monotonic()
now = lambda: time.monotonic() - T0
HOLE_START = a.pre
HOLE_END = a.pre + a.hole

def path_up(t):
    if t < HOLE_START or t >= HOLE_END:
        return True
    if a.flap > 0:
        k = int((t - HOLE_START) // a.flap)
        return k % 2 == 1   # first half-period down, then up, ...
    return False

# ---------------- fake egress proxy ----------------
lock = threading.Lock()
streams = set()
stats = {"connects": 0, "connects_down": 0, "connects_after_end": 0, "open_now": 0, "open_max": 0}
connect_times = []

def proxy_handle(c):
    with lock:
        stats["open_now"] += 1; stats["open_max"] = max(stats["open_max"], stats["open_now"])
    try:
        c.settimeout(10)
        buf = b""
        while b"\r\n\r\n" not in buf:
            ch = c.recv(4096)
            if not ch: return
            buf += ch
        t = now()
        up = path_up(t)
        with lock:
            stats["connects"] += 1
            connect_times.append(round(t, 2))
            if not up: stats["connects_down"] += 1
        if not up:
            if a.mode == "eof":
                return
            if a.mode == "200eof":
                c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                time.sleep(0.3)
                return
            if a.mode == "hang":
                while not path_up(now()) and now() < t + 120:
                    time.sleep(0.2)
                return
        c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        _, _, rest = buf.partition(b"\r\n\r\n")
        c.settimeout(30)
        hb = rest
        while b"HELLO\n" not in hb:
            ch = c.recv(4096)
            if not ch: return
            hb += ch
        c.sendall(b"SERVERHELLO\n")
        with lock: streams.add(c)
        c.settimeout(1.0)
        while True:
            if not path_up(now()):
                return          # path dropped: edge connection closes
            try:
                ch = c.recv(4096)
            except socket.timeout:
                continue
            if not ch: return
            c.sendall(ch)
    except OSError:
        pass
    finally:
        with lock:
            streams.discard(c); stats["open_now"] -= 1
        try: c.close()
        except OSError: pass

psrv = socket.socket(); psrv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
psrv.bind(("127.0.0.1", a.base)); psrv.listen(512)
def proxy_loop():
    while True:
        try: c, _ = psrv.accept()
        except OSError: return
        threading.Thread(target=proxy_handle, args=(c,), daemon=True).start()
threading.Thread(target=proxy_loop, daemon=True).start()

# ---------------- forwarder under test ----------------
ports = [a.base + 1 + i for i in range(4)]
env = dict(os.environ, CF_FWD_PORTS=",".join(map(str, ports)), SAND_EGRESS_TUNNEL_PROXY_ADDR=f"127.0.0.1:{a.base}")
for kv in filter(None, a.env.split(",")):
    k, v = kv.split("=", 1); env[k] = v
here = os.path.dirname(os.path.abspath(__file__))
flog = open(a.out + ".fwd.log", "w")
fwd_path = a.fwd if os.path.sep in a.fwd else os.path.join(here, f"fwd_{a.fwd}.py")
fp = subprocess.Popen(["nice", "-n", "19", sys.executable, fwd_path], env=env, stdout=flog, stderr=subprocess.STDOUT)
for _ in range(50):
    try:
        socket.create_connection(("127.0.0.1", ports[-1]), timeout=0.2).close(); break
    except OSError:
        time.sleep(0.1)

# ---------------- cloudflared-like connections ----------------
events = []
alive = [False] * 4
def ev(kind, i, **kw):
    with lock: events.append(dict(t=round(now(), 2), kind=kind, conn=i, **kw))

STOP = threading.Event()
# cloudflared model v2 (supervisor/supervisor.go runConnections + supervisor/tunnel.go Serve):
#  - Serve: one attempt (dial+TLS, 15 s deadline). On failure/loss: per-conn BackoffTimer, full jitter
#    in [0, 2*2^(n-1)] s -> 2,4,8,16,32 cap, then return err.
#  - Supervisor: index goes to tunnelsWaiting; a shared backoff timer (base tunnelRetryDuration=10 s,
#    interval 20 s, max 320 s, full jitter, retries grow until a grace reset) restarts ALL waiting tunnels.
sup_lock = threading.Lock()
sup = {"k": 0, "timer_at": None, "waiting": set()}
GEN = [0]            # cloudflared process generation (bumped on every modelled restart)
INIT = [False]       # True while a fresh process is in initialize() (conn 0 alone, no supervisor backoff)
socks_now = {}
start_evt = [threading.Event() for _ in range(4)]
for e_ in start_evt: e_.set()
def jit(mx):
    return mx if a.backoff == "worst" else rnd.uniform(0, mx)
def sup_enqueue(i):
    with sup_lock:
        sup["waiting"].add(i)
        if sup["timer_at"] is None:
            sup["k"] = min(sup["k"] + 1, a.retries)
            mx = min(10 * 2 ** sup["k"], 10 * 2 ** a.retries)
            d = jit(mx)
            sup["timer_at"] = now() + d
            ev("sup_timer", i, upto=mx, d=round(d, 2))
def sup_loop():
    while not STOP.is_set():
        with sup_lock:
            if sup["timer_at"] is not None and now() >= sup["timer_at"]:
                for j in sup["waiting"]: start_evt[j].set()
                sup["waiting"].clear(); sup["timer_at"] = None
        time.sleep(0.05)
def start_rest(gen):
    for j in range(1, 4):
        if GEN[0] != gen or STOP.is_set(): return
        threading.Thread(target=conn_loop, args=(j, gen), daemon=True).start()
        STOP.wait(1.0)
def restart_cloudflared(why):
    ev("restart", -1, why=why)
    GEN[0] += 1; gen = GEN[0]
    with sup_lock:
        sup["k"] = 0; sup["timer_at"] = None; sup["waiting"].clear()
    for e_ in start_evt: e_.set()          # wake sleeping old-generation loops so they exit
    for i, s_ in list(socks_now.items()):
        try: s_.close()
        except OSError: pass
    STOP.wait(a.restart_cost)
    INIT[0] = True
    for e_ in start_evt: e_.clear()
    start_evt[0].set()
    threading.Thread(target=conn_loop, args=(0, gen), daemon=True).start()
threading.Thread(target=sup_loop, daemon=True).start()
def conn_loop(i, gen=0):
    retries = 0
    first = True
    while not STOP.is_set() and GEN[0] == gen:
        if gen > 0 and first:
            first = False
        else:
            start_evt[i].wait()
        if STOP.is_set() or GEN[0] != gen: break
        start_evt[i].clear()
        t_start = now()
        s = None
        ok = False
        try:
            s = socket.create_connection(("127.0.0.1", ports[i]), timeout=a.deadline)
            socks_now[i] = s
            s.sendall(b"\x16HELLO\n")   # TLS-handshake-like first byte: p22b replays only TLS (QA N4)
            buf = b""
            while b"SERVERHELLO\n" not in buf:
                rem = a.deadline - (now() - t_start)
                if rem <= 0: raise socket.timeout("handshake deadline")
                s.settimeout(rem)
                ch = s.recv(4096)
                if not ch: raise ConnectionError("TLS handshake EOF")
                buf += ch
            ok = True
        except (OSError, ConnectionError) as e:
            ev("fail", i, err=type(e).__name__, took=round(now() - t_start, 2))
        if ok and GEN[0] != gen:
            ok = False
        if ok:
            alive[i] = True; retries = 0
            ev("registered", i, gen=gen)
            if gen > 0 and i == 0 and INIT[0]:
                INIT[0] = False
                threading.Thread(target=start_rest, args=(gen,), daemon=True).start()
            with sup_lock:
                if not sup["waiting"]: sup["k"] = 0
            s.settimeout(3)
            try:
                while not STOP.is_set():
                    s.sendall(b"p"); d = s.recv(64)
                    if not d: break
                    time.sleep(1)
            except OSError:
                pass
            alive[i] = False
            ev("lost", i, gen=gen)
        try: s and s.close()
        except OSError: pass
        if STOP.is_set() or GEN[0] != gen: break
        retries = min(retries + 1, a.retries)
        mx = 2 ** retries
        d = jit(mx)
        ev("sleep", i, upto=mx, d=round(d, 2))
        STOP.wait(d)
        if GEN[0] != gen: break
        if gen > 0 and i == 0 and INIT[0]:
            start_evt[0].set()             # startFirstTunnel: loops on its own backoff, no supervisor level
            continue
        sup_enqueue(i)

for i in range(4):
    threading.Thread(target=conn_loop, args=(i,), daemon=True).start()

# ---------------- tunnel-ready-watch.sh model ----------------
OPS = os.path.abspath(os.path.join(here, "..", "..", ".."))
WATCH = os.path.join(OPS, "tunnel-ready-watch.sh")
PROBE_FWD = os.path.join(OPS, "cf-edge-forward-p22b.py")
def real_decide(fails, code, gap, since, path="na", path_s=0):
    out = subprocess.run(["bash", WATCH, "decide", str(fails), str(code), str(int(gap)), str(int(since)), path, str(int(path_s))],
                         capture_output=True, text=True, env=dict(os.environ, ASTRO="/nonexistent-p22b-rig")).stdout.split()
    return int(out[0]), out[1]
def real_probe():
    penv = dict(os.environ, SAND_EGRESS_TUNNEL_PROXY_ADDR=f"127.0.0.1:{a.base}", CF_PROBE_PAYLOAD="HELLO\\n")
    return subprocess.run(["nice", "-n", "19", sys.executable, PROBE_FWD, "probe"], env=penv, capture_output=True).returncode == 0
def watch_loop():
    # cadence mirrors tunnel-ready-watch.sh: path down 5 s, path returned 1 s, otherwise 15 s
    cadence = {"down": 5.0, "returned": 1.0}
    STOP.wait(a.phase if a.phase >= 0 else rnd.uniform(0, 15))
    fails, last_poll, last_restart = 0, None, -1e9
    pstate, psince = "none", 0.0
    while not STOP.is_set():
        t = now()
        gap = 0 if last_poll is None else t - last_poll
        last_poll = t
        code = 200 if any(alive) else 503
        parg, ps = "na", 0
        if code == 200:
            pstate = "none"
        elif a.watch == "path":
            up = True if pstate == "returned" else real_probe()   # the script stops probing once the path is back
            tn = now()
            if up:
                if pstate == "down": pstate, psince = "returned", tn; ev("path_back", -1)
                elif pstate != "returned" and pstate != "up": pstate, psince = "up", tn
            elif pstate != "down":
                pstate, psince = "down", tn; ev("path_down", -1)
            if pstate == "returned" and any(alive):
                code, pstate = 200, "none"
            parg, ps = pstate, now() - psince
        fails, action = real_decide(fails, code, gap, now() - last_restart, parg, ps)
        if action == "restart":
            restart_cloudflared(f"{a.watch}:{parg}")
            last_restart = now(); pstate = "none"
        STOP.wait(cadence.get(pstate, 15.0) if a.watch == "path" else 15.0)
if a.watch in ("old", "path"):
    threading.Thread(target=watch_loop, daemon=True).start()

def fd_count(pid):
    try: return len(os.listdir(f"/proc/{pid}/fd"))
    except OSError: return -1
def rss_threads(pid):
    r = t = -1
    try:
        for line in open(f"/proc/{pid}/status"):
            if line.startswith("VmRSS"): r = int(line.split()[1])
            if line.startswith("Threads"): t = int(line.split()[1])
    except OSError: pass
    return r, t

samples = []
up_series = []
end_at = HOLE_END + a.post
first_up_after = None
while now() < end_at:
    t = now(); u = any(alive)
    up_series.append((round(t, 1), u))
    r, th = rss_threads(fp.pid)
    samples.append((round(t, 1), fd_count(fp.pid), r, th))
    if t >= HOLE_END and u and first_up_after is None:
        first_up_after = t
    if first_up_after is not None and t > first_up_after + 5 and t > HOLE_END + 5:
        break
    time.sleep(0.25)
STOP.set()
# public downtime: from HOLE_START, first time any conn registered at/after HOLE_END (or after hole start for flap)
regs = [e["t"] for e in events if e["kind"] == "registered" and e["t"] >= HOLE_START]
down_total = 0.0
prev = None
for t, u in up_series:
    if prev is not None and t >= HOLE_START and not prev[1]:
        down_total += t - prev[0]
    prev = (t, u)
first_reg_after_end = next((t for t in regs if t >= HOLE_END - 0.01), None)
# zombie check: CONNECTs reaching the proxy after a stop point are recorded too
time.sleep(1)
res = dict(watch=a.watch, restarts=sum(1 for e in events if e["kind"] == "restart"), retries=a.retries, fwd=a.fwd, mode=a.mode, hole=a.hole, flap=a.flap, seed=a.seed, backoff=a.backoff, deadline=a.deadline, env=a.env,
           hole_start=HOLE_START, hole_end=HOLE_END,
           downtime_s=round((first_reg_after_end - HOLE_START), 2) if first_reg_after_end else None,
           after_path_s=round(first_reg_after_end - HOLE_END, 2) if first_reg_after_end else None,
           down_total_s=round(down_total, 2),
           proxy=stats, fd_max=max(s[1] for s in samples), rss_max_kb=max(s[2] for s in samples),
           threads_max=max(s[3] for s in samples),
           cf_attempts=sum(1 for e in events if e["kind"] in ("fail", "registered")),
           cf_fail_kinds={k: sum(1 for e in events if e.get("err") == k) for k in set(e.get("err") for e in events if e.get("err"))},
           events=events, connect_times=connect_times)
fp.send_signal(signal.SIGTERM)
try: fp.wait(5)
except subprocess.TimeoutExpired: fp.kill()
json.dump(res, open(a.out, "w"), indent=1)
print(json.dumps({k: res[k] for k in ("watch", "retries", "restarts", "fwd","mode","hole","flap","seed","backoff","downtime_s","after_path_s","down_total_s","cf_attempts","fd_max","threads_max")}), flush=True)
