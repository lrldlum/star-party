#!/usr/bin/env python3
"""Local ASIAIR stand-in for tests: real Samba, read-only guest shares.

    sudo-capable box only. Nothing here touches a real ASIAIR or a real network.

    python scripts/asiair_sim.py start   # build the share tree, add loopback aliases, run smbd
    python scripts/asiair_sim.py stop    # stop smbd, remove the aliases
    python scripts/asiair_sim.py status

Layout (what current ASIAIR firmware writes):

    //10.0.0.1/EMMC Images/Autorun/Light/M13/Light_M13_5.0s_Bin1_gain0_20261113-221501_-10.0C_0001.fit
                         /Autorun/{Dark,Flat,Bias}/...        (must be skipped)
                         /Autorun/Light/M13/Preview/...       (must be skipped)
                         /Plan/Light/M42/Light_M42_60.0s_Bin1_L_gain100_...fit
    //10.0.0.1/Udisk Images/Autorun/Light/HorseHead/...
    //10.0.0.1/Images, //10.0.0.1/Samba                      (older firmware names, empty)

10.0.0.1 is added to `lo` so the "phone on the ASIAIR hotspot" path is real:
the app probes 10.0.0.1:445 exactly as it will in the field. A second Samba
instance on 127.0.0.22 is a decoy SMB box (a NAS with no ASIAIR shares) that
discovery must ignore, and the main instance also answers on 127.0.0.23 for
the subnet-probe test.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PUBLIC = REPO / "backend" / "tests" / "data" / "public"
ROOT = Path(os.environ.get("ASIAIR_SIM_DIR", "/tmp/asiair-sim"))
GATEWAY = "10.0.0.1"
SUBNET_HOST = "127.0.0.23"
DECOY_HOST = "127.0.0.22"
ALIASES = [GATEWAY, SUBNET_HOST, DECOY_HOST]
SHARES = {"EMMC Images": "emmc", "Udisk Images": "udisk", "Images": "images", "Samba": "samba"}


def sh(*cmd, check=True):
    return subprocess.run(list(cmd), check=check, capture_output=True, text=True)


def populate():
    for d in SHARES.values():
        (ROOT / "shares" / d).mkdir(parents=True, exist_ok=True)
    emmc = ROOT / "shares" / "emmc"
    m13 = emmc / "Autorun" / "Light" / "M13"
    m13.mkdir(parents=True, exist_ok=True)
    for i in range(1, 5):  # 0005 is held back: tests "shoot" it during live mode
        src = PUBLIC / f"M13_blue_{i:04d}.fits"
        dst = m13 / f"Light_M13_5.0s_Bin1_gain0_20261113-2215{i:02d}_-10.0C_{i:04d}.fit"
        shutil.copyfile(src, dst)
        t = time.time() - 3600 + i * 12
        os.utime(dst, (t, t))
    (m13 / "Preview").mkdir(exist_ok=True)
    shutil.copyfile(PUBLIC / "M13_blue_0001.fits", m13 / "Preview" / "Preview_M13_0001.fit")
    shutil.copyfile(PUBLIC / "M13_blue_0002.fits", m13 / "Stacked_M13_master.fit")
    for kind in ("Dark", "Flat", "Bias"):
        d = emmc / "Autorun" / kind
        d.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PUBLIC / "M13_blue_0003.fits", d / f"{kind}_5.0s_Bin1_gain0_0001.fit")
    (emmc / "Autorun" / "Light" / "M13" / "notes.txt").write_text("not a FITS\n")
    # Plan lights with full ASIAIR/ZWO headers from the engine's synthesizer.
    m42 = emmc / "Plan" / "Light" / "M42"
    m42.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(REPO / "backend"))
    sys.path.insert(0, str(REPO / "backend" / "tests"))
    from engine_helpers import justin_rig, write_lights  # noqa: E402

    tmp = ROOT / "tmp_m42"
    paths = write_lights(tmp, justin_rig(), 2, exptime=60.0)
    for i, p in enumerate(paths, 1):
        shutil.move(p, m42 / f"Light_M42_60.0s_Bin1_L_gain100_20261113-2301{i:02d}_-10.0C_{i:04d}.fit")
    shutil.rmtree(tmp, ignore_errors=True)
    hh = ROOT / "shares" / "udisk" / "Autorun" / "Light" / "HorseHead"
    hh.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PUBLIC / "HorseHead.fits", hh / "Light_HorseHead_65.0s_Bin1_gain100_20261112-201000_-5.0C_0001.fit")
    sh("chmod", "-R", "a+rX", str(ROOT / "shares"))


def conf(name, listen, shares):
    run = ROOT / name
    for d in ("private", "lock", "state", "cache", "pid", "log", "ncalrpc", "binddns"):
        (run / d).mkdir(parents=True, exist_ok=True)
    lines = [
        "[global]",
        "   workgroup = WORKGROUP",
        "   server role = standalone server",
        "   security = user",
        "   map to guest = Bad User",
        "   guest account = nobody",
        "   restrict anonymous = 0",
        "   server min protocol = SMB2_02",
        "   server max protocol = SMB3",
        "   server signing = disabled",
        "   load printers = no",
        "   disable spoolss = yes",
        "   disable netbios = yes",
        "   smb ports = 445",
        f"   interfaces = {' '.join(listen)}",
        "   bind interfaces only = yes",
        f"   private dir = {run}/private",
        f"   lock directory = {run}/lock",
        f"   state directory = {run}/state",
        f"   cache directory = {run}/cache",
        f"   pid directory = {run}/pid",
        f"   log file = {run}/log/smbd.log",
        f"   ncalrpc dir = {run}/ncalrpc",
        f"   binddns dir = {run}/binddns",
        "   log level = 1",
        "",
    ]
    for share, path in shares.items():
        lines += [f"[{share}]", f"   path = {path}", "   browseable = yes", "   read only = yes",
                  "   guest ok = yes", "   force user = nobody", ""]
    p = run / "smb.conf"
    p.write_text("\n".join(lines))
    return p


def start():
    stop(quiet=True)
    populate()
    for ip in ALIASES:
        sh("sudo", "ip", "addr", "add", f"{ip}/32", "dev", "lo", check=False)
    main = conf("main", [GATEWAY, SUBNET_HOST], {k: str(ROOT / "shares" / v) for k, v in SHARES.items()})
    decoy_dir = ROOT / "shares" / "decoy"
    decoy_dir.mkdir(parents=True, exist_ok=True)
    decoy = conf("decoy", [DECOY_HOST], {"Public": str(decoy_dir)})
    for c in (main, decoy):
        sh("sudo", "smbd", "-D", "-s", str(c))
    deadline = time.time() + 15
    while time.time() < deadline:
        r = sh("smbclient", "-N", "-L", f"//{GATEWAY}", "-m", "SMB3", check=False)
        if "EMMC Images" in r.stdout:
            print(f"ASIAIR sim up on {GATEWAY}:445 and {SUBNET_HOST}:445 (decoy {DECOY_HOST}:445); root {ROOT}")
            return
        time.sleep(0.5)
    raise SystemExit("smbd did not come up:\n" + r.stdout + r.stderr)


def stop(quiet=False):
    for name in ("main", "decoy"):
        pidfile = ROOT / name / "pid" / "smbd-smb.conf.pid"
        pids = list((ROOT / name / "pid").glob("*.pid")) if (ROOT / name / "pid").exists() else []
        for pf in pids:
            try:
                pid = int(pf.read_text().strip())
                sh("sudo", "kill", str(pid), check=False)
            except ValueError:
                pass
    sh("sudo", "pkill", "-f", f"smbd -D -s {ROOT}", check=False)
    time.sleep(0.5)
    for ip in ALIASES:
        sh("sudo", "ip", "addr", "del", f"{ip}/32", "dev", "lo", check=False)
    if ROOT.exists():
        sh("sudo", "rm", "-rf", str(ROOT), check=False)
    if not quiet:
        print("ASIAIR sim stopped")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "start":
        start()
    elif cmd == "stop":
        stop()
    else:
        print(sh("smbclient", "-N", "-L", f"//{GATEWAY}", check=False).stdout)
