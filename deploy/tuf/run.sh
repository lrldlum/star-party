#!/bin/bash
# StarPartyLive supervisor (runs as root in WSL distro StarPartyLive; started by the Windows logon task).
# Keeps dockerd, the compose stack and cloudflared up. Foreground: its wsl.exe also keeps the distro alive.
S=/srv/starparty; L=$S/logs; mkdir -p $L
exec 9>/run/starparty-run.lock; flock -n 9 || { echo "already running"; exit 0; }
log(){ echo "$(date -u +%FT%TZ) $*" >> $L/supervisor.log; }
export ASTRO_DATA=$S/data
compose(){ (cd $S/app && docker compose -p repo -f docker-compose.yml -f docker-compose.override.yml -f docker-compose.tuf.yml "$@"); }
CF_ENABLED=$S/tunnel/ENABLED   # cloudflared only runs when this flag file exists (set at cutover)
last_cf=0; fails=0
log "start pid $$"
while true; do
  if ! docker info >/dev/null 2>&1; then
    log "dockerd not up; starting"
    pgrep -x dockerd >/dev/null || nohup dockerd >> $L/dockerd.log 2>&1 &
    for i in $(seq 1 30); do docker info >/dev/null 2>&1 && break; sleep 2; done
    docker info >/dev/null 2>&1 && compose up -d --no-build >> $L/compose.log 2>&1 && log "stack up"
  fi
  if [ ! -f $S/STACK_HOLD ]; then
    n=$(compose ps --status running -q 2>/dev/null | wc -l)
    [ "$n" -lt 5 ] && { log "only $n/5 running; compose up"; compose up -d --no-build >> $L/compose.log 2>&1; }
  fi
  if [ -f $CF_ENABLED ]; then
    now=$(date +%s)
    if ! pgrep -f 'cloudflared tunnel --config /srv/starparty/tunnel/config.yml' >/dev/null; then
      if [ $((now-last_cf)) -ge 30 ]; then
        log "cloudflared not running; starting"
        nohup cloudflared tunnel --config $S/tunnel/config.yml run >> $L/cloudflared.log 2>&1 &
        last_cf=$now; fails=0
      fi
    else
      r=$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:20290/ready)
      if [ "$r" = 200 ]; then fails=0; else fails=$((fails+1)); fi
      if [ $fails -ge 4 ] && [ $((now-last_cf)) -ge 120 ]; then
        log "cloudflared /ready=$r x$fails; restarting"
        pkill -f 'cloudflared tunnel --config /srv/starparty/tunnel/config.yml'; sleep 3
        nohup cloudflared tunnel --config $S/tunnel/config.yml run >> $L/cloudflared.log 2>&1 &
        last_cf=$now; fails=0
      fi
    fi
  fi
  # keep logs bounded
  for f in $L/*.log; do [ $(stat -c %s "$f") -gt 52428800 ] && tail -c 10485760 "$f" > "$f.t" && mv "$f.t" "$f"; done
  sleep 15
done
