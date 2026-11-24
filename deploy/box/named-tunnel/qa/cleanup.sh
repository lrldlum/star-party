#!/usr/bin/env bash
# Delete the accounts + party a qa/smoke.mjs run created (box-local admin API; @example.com only, refused otherwise).
# Usage: cleanup.sh <smoke-output.json> [api=http://127.0.0.1:8741]
set -eu
f=$1; api=${2:-http://127.0.0.1:8741}
enc() { python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1]))' "$1"; }
pid=$(jq -r '.party_id // empty' "$f"); host=$(jq -r '.accounts[0] // empty' "$f")
case "$host" in *@example.com) ;; *) echo "refusing: host '$host' is not @example.com"; exit 1 ;; esac
[ -n "$pid" ] && curl -s -X DELETE "$api/api/admin/parties/$pid?confirm_host_email=$(enc "$host")"; echo
for i in 0 1; do
  uid=$(jq -r ".user_ids[$i] // empty" "$f"); em=$(jq -r ".accounts[$i] // empty" "$f")
  case "$em" in *@example.com) [ -n "$uid" ] && curl -s -X DELETE "$api/api/admin/users/$uid?confirm_email=$(enc "$em")"; echo ;; esac
done
