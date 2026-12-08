#!/bin/bash
# Runs inside the TUF's WSL distro (StarPartyLive) as root. Usage: run_on_tuf.sh <check.py> <frames_dir> [n_frames]
# Captures nvidia-smi (+ Windows per-process GPU memory) every ~5 s while gpu_iphone_path_check.py stacks through the iPhone API path.
set -u
PY=$1; FR=$2; N=${3:-4}; OUT=/srv/starparty/gpu_out; rm -rf $OUT; mkdir -p $OUT
START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
( while [ ! -f $OUT/stop ]; do
    echo "=== $(date '+%F %T %Z')"; nvidia-smi; nvidia-smi --query-compute-apps=pid,process_name,used_gpu_memory --format=csv
    nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader | sed 's/^/util,mem: /'
    powershell.exe -NoProfile -Command "(Get-Counter '\GPU Process Memory(*)\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples | ? CookedValue -gt 20MB | Sort CookedValue -Desc | Select -First 6 | % { '{0}  {1:N0} MB' -f \$_.InstanceName, (\$_.CookedValue/1MB) }" 2>/dev/null | tr -d '\r' | sed 's/^/win-gpu-proc: /'
    echo "--- containers (python procs): api=$(docker top repo-api-1 2>/dev/null | grep -c python) worker=$(docker top repo-worker-1 2>/dev/null | grep -c python)"
    sleep 3; done ) > $OUT/nvidia-smi.txt 2>&1 &
BASE=https://app.polaroystarparty.com
[ "$(curl -s -m 8 -o /dev/null -w '%{http_code}' $BASE/api/health)" = 200 ] || BASE=http://127.0.0.1:8751
echo "base $BASE" | tee $OUT/check.log
docker run --rm --network host -v "$FR":/frames:ro -v "$PY":/check.py:ro repo-api:latest python /check.py --base $BASE --frames /frames --n $N 2>&1 | tee -a $OUT/check.log
touch $OUT/stop; sleep 8
{ echo "# api/worker log lines since $START"; for c in repo-api-1 repo-worker-1; do echo "## $c"; docker logs --since $START $c 2>&1 | grep -iE 'stack backend|cuda|gpu|redoing|backend=' | head -20; done
  echo "## startup (full container log)"; for c in repo-api-1 repo-worker-1; do docker logs $c 2>&1 | grep -iE 'stack backend' | head -2 | sed "s/^/$c: /"; done
  echo "## compose env"; for c in repo-api-1 repo-worker-1; do docker exec $c sh -c 'echo "$HOSTNAME STACK_BACKEND=$STACK_BACKEND"'; done
  echo "## engine gpu probe (fresh process in the worker container)"; docker exec repo-worker-1 python -c "from app.engine import gpu; print('startup_check ->', gpu.startup_check()); print('backend=' + gpu.backend_name())" 2>&1 | tail -3
} > $OUT/worker-log.txt 2>&1
echo finished
