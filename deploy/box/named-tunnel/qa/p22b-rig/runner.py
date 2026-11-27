#!/usr/bin/env python3
"""Run harness.py jobs (one per line in a jobs file) at nice 19, 12 at a time, on loopback ports 28700-28990."""
import os, queue, subprocess, sys, threading
jobs = [l.strip() for l in open(sys.argv[1]) if l.strip() and not l.startswith("#")]
outdir = sys.argv[2]; os.makedirs(outdir, exist_ok=True)
here = os.path.dirname(os.path.abspath(__file__))
bases = queue.Queue()
for b in range(28700, 28990, 10): bases.put(b)
lock = threading.Lock(); sem = threading.Semaphore(int(os.environ.get("RIG_PAR", "12")))
def work(j):
    with sem:
        b = bases.get()
        try:
            args = j.split(); i = args.index("--name"); name = args[i + 1]; del args[i:i + 2]
            r = subprocess.run(["nice", "-n", "19", sys.executable, os.path.join(here, "harness.py"), "--base", str(b), *args,
                                "--out", f"{outdir}/{name}.json"], capture_output=True, text=True, timeout=1200)
            with lock:
                open(f"{outdir}/summary.jsonl", "a").write(r.stdout)
                if r.returncode: open(f"{outdir}/errors.log", "a").write(f"{name} rc={r.returncode}\n{r.stderr[-2000:]}\n")
        finally:
            bases.put(b)
ts = [threading.Thread(target=work, args=(j,)) for j in jobs]
for t in ts: t.start()
for t in ts: t.join()
print("DONE", flush=True)
