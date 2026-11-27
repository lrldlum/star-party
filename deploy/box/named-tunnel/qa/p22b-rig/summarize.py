#!/usr/bin/env python3
"""Table of after-path-return seconds per scenario/config from a runner output dir."""
import collections, glob, json, os, statistics, sys
d = sys.argv[1]
rows = collections.defaultdict(list); worst = {}; total = collections.defaultdict(list); rst = collections.defaultdict(list)
POST = 240
for f in sorted(glob.glob(os.path.join(d, "*.json"))):
    r = json.load(open(f))
    name = os.path.basename(f)[:-5]
    scen, cfg, run = name.split("_")
    v = r["after_path_s"]
    v = v if v is not None else float("inf")
    if run == "worst":
        worst[(scen, cfg)] = v
    else:
        rows[(scen, cfg)].append(v); total[(scen, cfg)].append(r["down_total_s"]); rst[(scen, cfg)].append(r.get("restarts", 0))
fmt = lambda x: ">240" if x == float("inf") else f"{x:.1f}"
print(f"{'scenario':10} {'cfg':4} {'after path returns, per seed (s)':40} {'median':>7} {'max':>6} {'worst-backoff':>13} {'down med':>9} restarts")
for k in sorted(rows):
    v = rows[k]
    print(f"{k[0]:10} {k[1]:4} {', '.join(fmt(x) for x in v):40} {fmt(statistics.median(v)):>7} {fmt(max(v)):>6} "
          f"{fmt(worst[k]) if k in worst else '-':>13} {statistics.median(total[k]):9.1f} {sum(rst[k])}")
