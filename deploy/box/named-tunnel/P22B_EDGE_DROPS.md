# P2-2b: named-tunnel edge drops — rework after QA CHANGES REQUIRED (a610de3, 497f230) and PASS WITH NOTES (89899da)

**Updated:** 2026-11-27 · **Branch:** `tunnel-edge-resilience` (worktree `/workspace/astro/repo-p22b`)
**Status:** built and tested OFF-LIVE only. **Not deployed.** The live deploy needs Justin's own OK.
QA reviews: `/workspace/reviewer/starparty/review_p22b_a610de3.md`, `review_p22b_497f230.md` (round 2),
`review_p22b_89899da.md` (round 3: PASS WITH NOTES; NEW-1..NEW-7 fixed below), `review_p22b_7504ab5.md`
(round 4: PASS WITH NOTES; S-1, R3-1..R3-3 fixed below).
The first version (a610de3) and its long incident timeline: `git show a610de3:deploy/box/named-tunnel/P22B_EDGE_DROPS.md`.
Never printed: tunnel credentials, tokens or secrets.

**What changes on deploy (one line):** the named tunnel moves to its own retrying forwarder on 7854–7857 with
`cloudflared --retries 2`, and the watch stops restarting it while the egress path is dark and restarts it ~3–8 s after
the path returns, so a 100 s 200-then-EOF hole costs ~6 s (max ~9–10 s) after the path is back instead of ~22 s today;
the public URL being down >30 s is recorded (not notified); OTA, Riftkeepers and the 7844 forwarder are unchanged.

## Plain-English summary for Justin

The site drops for a minute or two (sometimes much longer) because the box's single route out to Cloudflare goes dark
for a while. The usual way it fails is sneaky: the route says "connected" and then hangs up. Two things made the
outages longer than the dark spell itself: the tunnel program waits longer and longer between retries, and our own
watchdog restarted it while the route was still dark, which reset it into an even slower retry cycle. The fix: a new
forwarder for the permanent address that quietly retries the "connected-then-hung-up" case, a cap on the tunnel
program's retry wait, and a watchdog that checks the route first, never restarts during a dark spell, and restarts
about 3–8 seconds after the route is back. In QA's model a 100-second dark spell then costs about 6 seconds after the
route returns (5–10 s expected) instead of about 22 seconds today. It also records when the public site has been down
for more than 30 seconds. Box freezes themselves (the box pausing for 20–50 minutes) can't be fixed from inside the box.

## Root cause (corrected per QA)

- **One egress path.** All forwarder ports CONNECT through the single box egress proxy `127.0.0.1:8791`; all 4 HA
  connections die in the same second (Nov 24: 19:52, 21:52, 22:34, 23:08, 23:48, 00:00; Nov 27: 03:01, 05:51, 08:49,
  10:08, 11:07, 12:09).
- **The usual failure is 200-then-EOF**, not a CONNECT failure: the proxy answers `200` and closes the stream before the
  first byte. cloudflared logs `TLS handshake with edge error: EOF` / `connection with edge closed`; the live forwarder
  logs nothing (it only logs CONNECT failures; `cf-edge-forward.log` has no lines on Nov 27).
- **Hole length is not measured as 90 s.** `graceS:90` is a proxy setting. Bounded holes: ≤18 s to ~105 s; short holes
  self-heal in ~12 s if cloudflared is left alone.
- **Amplifiers we control:** (a) cloudflared's two backoff levels (per connection 0–32 s, supervisor 0–320 s);
  (b) restarts issued while the path is still dark: the watch (21:52, 23:08, 23:49 on Nov 24; 08:50, 10:08 on Nov 27,
  both right after a box-freeze gap of 2741 s / 2842 s) and the supervisor loop (09:18:46, 10:47:07 on Nov 27,
  seconds after the watch's own restart).
- **Not controllable from the box:** host VM-fork pauses and box freezes. On Nov 27 tunnel.log is silent from 08:50:15
  to 09:18:43 (the box itself was frozen); registration took 1–3 s once it thawed.

## What changed (opt-in via 4 keys in `$ASTRO/tunnel.env`)

With the keys unset the scripts make the same decisions as 0ad4ead (QA N1, now tested): no restart gate, no public
alert from the watch, the 0ad4ead `pgrep` forwarder check. The one deliberate change that applies regardless of the
keys is the kill (QA D6): cloudflared is stopped only after checking the pid really is cloudflared with that exact
command line (named pidfile first), never by `pkill -f`; "is it running" checks use the same verification.

### Round 4: QA review_p22b_7504ab5.md (PASS WITH NOTES; fixed before any deploy)

| QA item | Fix | Test (fails on 7504ab5, passes now) |
|---|---|---|
| S-1 a wrong probe stays trusted for up to 1 h after a "probe was right" | QA's `fixprop1.patch`: the "probe was right" branch also sets `trust_checked=0`, so the probe is re-checked on the next /ready-200 poll. `PROBE_CHECK_SEC` 3600 → 900 s (≤ 2 CONNECTs per 15 min). No extra cap on the hold: QA showed a 120 s cap breaks NEW-2; `PATH_HOLD_MAX` stays 600 s | QA `wedge.sh PRE=30 W2=700` (broken probe, two wedges): 7504ab5 wedge 1 601.0 s / wedge 2 608.5 s; now 600.0 s / **22.4 s** (wedge 1 is inherent: the probe is still trusted then). NEW-2 still holds: `scenario.sh PRE=0 LAG=12` 0 mid-hole, restart +3.7 s; probe on 300 s dark 0 / +5.6 s; keys unset = 0ad4ead (−274.8/−182.6/−90.3, +1.9 s) |
| R3-1 duplicate watch race (check-then-write) | The watch holds `flock -n` on `$WATCH_PIDFILE.lock` (fd 9) for its life; a second copy logs and exits. fd 9 is closed for every child (`9>&-`: recover start / restart-ready, probe, alert, the loop's sleeps), so neither cloudflared nor an orphaned sleep keeps the lock | QA `watchdup/dup.sh` (two loops started at the same instant, 20 trials): 7504ab5 **19/20** with 2 watches, now **0/20**. Watch selftest 2p: second watch exits; cloudflared started by a watch does not hold the lock; a watch started right after a TERM gets the lock |
| R3-2 failed cutover left the 4 keys on | If `restart-ready` fails inside `cutover`, the keys are turned back off before the STOP (and it says to run `rollback-fast` if cloudflared nonetheless runs on 7854–7857) | deploy selftest "R3-2: restart-ready fails in cutover -> STOP with the 4 keys turned back off (tunnel.env == backup)" (QA `r3_X1`: 7504ab5 left keys=4) |
| R3-3 sweep notes (docs) | Deploy and Rollback sections below: rollback-full's restored 0ad4ead supervisor has no `SKIP_SWEEP` and runs the live test-leftover sweep (never two at once: the sweep guard runs first); after the deploy's supervisor restart, crashed-test leftovers are not swept until the next supervisor start | – |

### Round 3: QA review_p22b_89899da.md (PASS WITH NOTES; fixed before any deploy)

| QA item | Fix | Test (fails on 89899da, passes now) |
|---|---|---|
| NEW-1 double restart not stopped (probe on) | `named_restart_gate`: "recent restart" = the named cloudflared's own process age (`ps -o etimes=`, QA's patch), not `run()`'s `last_restart_at` (read before its 30 s recheck sleep). With the probe on, `run()` also no longer overwrites a newer `last_restart_at` written by the watch. Keys unset: unchanged (gate off) | QA `gate/race2.sh` + `race.sh`: 89899da `QA_DO_RESTART_CALLED`, now `skip ready_200_after_recent_restart(2s ago)`; zombie case (11 s old, gate 10 s) still restarts; keys unset still = 0ad4ead. `p22b-selftest.sh` "NEW-1: watch restart during run()'s recheck -> run() skips (1 restart, not 2)" + "kept the watch's newer last_restart_at" |
| NEW-2 one early "down" distrusts a good probe for 1 h | A "down" while /ready is 200 is only *pending*: if /ready drops before the re-check the probe was right (still trusted); only a second "down" ≥ `PROBE_DISAGREE_SEC` (60 s) later with /ready 200 all along marks it untrusted. An untrusted probe is re-checked every `PROBE_BAD_RECHECK_SEC` (300 s), not hourly | QA `watchloop/scenario.sh PRE=0 LAG=12` (300 s dark): 89899da 4 mid-hole restarts and none after the return; now 0 mid-hole and a `path_returned` restart at +3.1 s. Unchanged: probe on 300 s dark 0 / +6.3 s; keys unset = 0ad4ead to 0.1 s. Watch selftest 2o (new), 2m (two disagreements → untrusted → old rule). **Trade-off:** a probe that always says "down" is now distrusted only after ~60 s of /ready 200, so a hole that starts within the first minute after a watch start is held up to `PATH_HOLD_MAX` (600 s) (QA scenario BROKEN=1: 0 restarts in 300 s + 40 s); with the hole 90 s after the start it is distrusted and the old rule runs (4 restarts, like 0ad4ead). `probe-gate` at deploy is the guard against such a probe |
| NEW-3 env-on → cutover window | Step order is now `restart-supervisor` (keys still off: new code = 0ad4ead decisions) → `cutover`, and `cutover` does gates → keys on → the one restart back to back. `env-on` on its own refuses | deploy selftest "dark path at cutover -> STOP, keys NOT set", "a watch-style restart-ready after the refused cutover stays on the old ports" (= QA X4: 89899da cut over with `--retries 2`, now old ports) |
| NEW-4 watch gap / two sweeps | `restart-supervisor` (and `rollback-full`, before touching anything) refuses while a `testclean.py sweep` process runs (`SWEEP_WAIT=900` to wait instead). The supervisor is started with `SKIP_SWEEP=1` (new in `supervisor.sh`; unset = unchanged) and the deploy starts the new watch itself right away; a watch exits if the pidfile already names a live watch, so there is never a second one | deploy selftest: sweep running → refuses, nothing killed; restart with a 20 s fake sweep configured → no sweep, watch up in ~4 s, exactly 1 watch after the supervisor's own `ensure_ready_watch`; watch selftest 2p. QA X5: 89899da left 2 sweeps, now refuses (1 sweep, supervisor untouched) |
| NEW-5 stale backup pointer | `rollback-full` renames `p22b-backup.path` → `p22b-backup.path.used-<ts>`; `backup` refuses a pointer whose live files match neither the backup nor the new source | deploy selftest "retired the backup pointer", QA X3 ("second deploy took a fresh backup; its rollback-full kept the later live change"), "refuses a stale pointer" |
| NEW-6 cutover / rollback not idempotent | `cutover` is a no-op ("already cut over") when the keys are on and cloudflared already runs on 7854–7857 with `--retries 2`; `rollback-fast` skips the restart when it already runs on the old ports; `rollback-full` rerun says "already rolled back" | deploy selftest reruns; QA X2: 89899da 2+2 restarts, now 1+1 |
| NEW-7 nits | Watch header says `PATH_HOLD_MAX (600)`; recover header no longer says pkill; overflow log line now says "stream aborted (upstream got a partial prefix, then EOF; client closed)"; with keys unset the watch's restart log line is 0ad4ead's again ("failed >= 2 polls in a row"). Install target: see "Install into the live checkout" below | `test_n3_oversize_hold_buffer_aborts_visibly` (checks "stream aborted") |

**Install into the live checkout (QA NEW-7).** `install` writes into `/workspace/astro/repo/deploy/box` because
`start-supervisor.sh`, `supervisor.sh` and the watch run from there; a copy elsewhere would need those changed too.
It is safe because each file is staged in the same filesystem and renamed in (running bash keeps reading its old
inode), and nothing on the box pulls that checkout automatically. The checkout shows the files as modified/untracked
until `rollback-full`: **do not `git pull`/`reset`/`checkout` in `/workspace/astro/repo` between install and
rollback-full.** `backup` records `git rev-parse HEAD` and `git status`, and `smoke` warns if HEAD moved. The D6 kill
and "is running" checks apply from install on; the restart decisions change only at cutover (keys on).

### Round 2: QA review_p22b_497f230.md

| QA item | Fix | Test (fails on 497f230, passes now) |
|---|---|---|
| N1 keys unset ≠ 0ad4ead | `named_restart_gate` returns at once unless `NAMED_PATH_PROBE=1`. With it on, /ready 200 skips only if the last restart was < `NAMED_GATE_RECENT_SEC` (120 s) ago (the double restart); otherwise a "/ready 200 but public 530" tunnel is still restarted. The watch runs the alert only with `NAMED_PUBLIC_ALERT=1`. Keys unset → the 0ad4ead `pgrep` forwarder check, no pidfile | `p22b-selftest.sh`: "N1: keys unset, /ready 200, public 530 sustained -> run() restarted" (+ probe-on/old-restart, gate-off, alert on/off, forwarder path); QA's `gate/case.sh` on the new code: `QA_DO_RESTART_CALLED` (497f230: `skip ready_already_200`) |
| N2 SIGTERM deadlock | Handler only records the signal (no I/O, no lock). Main loop polls the flag, `stop()` does `shutdown(SHUT_RDWR)` on the listeners (wakes `accept`) with a 1 s accept timeout as backstop, logs "shut down" afterwards in a daemon thread (2 s cap), then `os._exit` | `test_n2_double_sigterm_with_blocked_stdout_exits` (port of QA's `unit/sig_fifo.sh`); QA's `sig_fifo.sh` itself: new "exited", 497f230 "HUNG" |
| N3 hold drops client bytes | Bytes arriving during the first-byte wait are forwarded to the current upstream AND kept for a replay; more than 256 KB before the first upstream byte aborts the stream with a "stream aborted …" log line (wording fixed in round 3, NEW-7) | `test_n3_client_bytes_during_first_byte_wait_reach_upstream`, `test_n3_oversize_hold_buffer_aborts_visibly` |
| N4 replay duplicates | Replay only when the first byte is 0x16 (TLS handshake). Anything else: CONNECT retries only before a byte is sent, then sent once and piped; never resent | `test_n4_non_tls_bytes_are_not_replayed` (497f230: 4 CONNECTs) |
| N5 cap counts healthy streams | The slot is released as soon as a stream starts piping; the cap is on held dials only | `test_n5_cap_counts_only_held_dials` (497f230: stream 5 of 8 refused at cap 4) |
| N6 input validation | Forwarder: every `CF_FWD_*` range-checked (hold 1–14.5 s, connect/first-byte 0.5–14 s, max_clients 4–1024, …), bad → default + `config:` log line. `NAMED_CF_RETRIES` only 1–5, `NAMED_CF_EDGE_PORTS` only a comma list of 1024–65535 (else ignored → old ports/default retries, logged at the named start), `NAMED_GATE_RECENT_SEC` 10–900. Watch: `READY_FAST_INTERVAL`, `PATH_*`, `PROBE_CHECK_SEC` range-checked, `config:` line at start | `test_n6_bad_env_falls_back_to_defaults`; `p22b-selftest.sh` "N6: NAMED_CF_RETRIES=64 and NAMED_CF_EDGE_PORTS=78x4,"; watch selftest 2n |
| N7 probe that never answers | (1) deploy step 2 is a hard gate: `p22b-deploy.sh probe-gate` stops unless the probe prints `up … first_byte=0x16` (or 0x15); (2) `PATH_HOLD_MAX` 3600 → 600 s; (3) trust check: on the first /ready-200 poll after start and then every `PROBE_CHECK_SEC` (900 s since round 4; was hourly), the watch probes once; a probe that says "down" while /ready is 200 is not trusted (its "down" = unknown = old restart rule) until it says "up" during a 200 again (refined in round 3, NEW-2: two disagreements ≥ 60 s apart, re-check every 5 min) | `p22b-deploy-selftest.sh` probe gate (200-then-EOF → STOP, non-TLS → STOP, 0x16 → OK); watch selftest 2m |
| N8 alert understated | `PUBLIC_STALE_SEC` 60 → 150 (> 90 s restart-ready + a poll) | alert selftest |
| D1 mixed versions / partial file | `p22b-deploy.sh install`: stage in `$L/.p22b-new/`, then `mv` each file (atomic rename; running readers keep the old inode). With N1 fixed the restart decisions are unchanged until cutover (the verified kill applies from install on) | `p22b-deploy-selftest.sh` install |
| D2 pidfile → dead pid | `supervisor.sh ensure_one_forwarder` writes the pidfile only after that pid owns every port (read from `/proc`); a copy that lost the bind race never writes it. `fwd-start` reuses that code and is a no-op when up | `p22b-selftest.sh` "D2: concurrent starts", "rerun while up"; deploy selftest fwd-start |
| D3 tunnel.env edit | `env-on`: remove-then-add the 4 keys into a temp file, `mv` (idempotent) | deploy selftest "env-on twice: 4 keys once each" |
| D4 unverified kills / watch gap | Every pidfile kill checks `/proc/<pid>/cmdline` first (TERM, ≤5 s, re-check, KILL, verify). `restart-supervisor` retries the start once, then WAITS for a new `READY_WATCH started` line (the supervisor runs the test-leftover sweep, up to 900 s, before it starts the watch) and stops non-zero on timeout | deploy selftest: stale pidfile → stranger not killed; waits behind a fake sweep; times out → STOP |
| D5 rollbacks not exact | `rollback-fast`: keys out (tunnel.env then equals the backup), one restart onto 7844–7847, checked kill of the p22b forwarder, pidfile removed, ports verified free. `rollback-full`: + every script restored from the backup and **sha256-checked**, files absent before the deploy removed (alert script, p22b forwarder in repo and `/usr/local/bin`), logs, pidfile and `tunnel_public_down.state` removed, supervisor restarted (waits for the watch) | deploy selftest: scripts sha256 == 0ad4ead, all leftovers gone |
| D6 pkill | `tunnel-mode.sh cf_kill_verified` / `cf_verified_pids` (cloudflared argv + exact command-line prefix, pidfile first) used by `do_restart`, start/"is running" checks, the watch and all selftests | `p22b-selftest.sh` "D6: … left a pattern-matching non-cloudflared process alone", "no pkill in …"; deploy selftest "no pkill call in any step" |
| docs | Numbers corrected to QA's measurements (below); `p22b-selftest.sh` header fixed | – |
| test hygiene | `test_cf_edge_forward_p22b.py` removes its `/tmp/p22b-fwd-test-*` dirs (`addCleanup`-style, after the forwarder is stopped); the 52 old ones were deleted | `ls /tmp/p22b-fwd-test-*` empty after a full run |

### Round 1: QA review_p22b_a610de3.md

| QA item | Fix | Test (fails before, passes after) |
|---|---|---|
| P1-1 200-then-EOF | New `cf-edge-forward-p22b.py` (named tunnel only): buffers the client's ClientHello, CONNECTs, replays it, waits for the **first upstream byte**; EOF/timeout before it = failed attempt, retried with a fresh CONNECT, alternating region1/region2 | `test_p1_1_replay_after_200_then_eof`, `test_retries_alternate_regions` |
| P1-2 hold vs 15 s dial deadline | Hold capped at 12 s. `NAMED_CF_RETRIES=2` → `cloudflared --retries 2` (real binary: per-connection wait "up to 2s/4s", max gap 4.0 s vs 32 s default; process keeps running). Path-aware watch (below) | `test_p1_2_hold_capped_under_cloudflared_deadline`; watch selftest 2k; real-binary run |
| P1-2 restart mid-hole | `tunnel-ready-watch.sh` probes the path (`cf-edge-forward-p22b.py probe`: ≤1 CONNECT per region + TLS ClientHello) only while /ready ≠ 200; holds while dark (probes every 5 s, at most `PATH_HOLD_MAX` 600 s); restarts 3 s after the path returns if cloudflared hasn't reconnected (3–8 s in practice: grace + probe cadence); probe error ⇒ old rule. The supervisor-loop restart (`recover-stale-tunnel.sh run`) has the same gate (see N1 for the /ready-200 rule) | decide table rows (a610de3 returns `restart` for `down`), selftest 2k/2l, `p22b-selftest.sh` gate tests |
| P1-3 ports not persisted | `NAMED_CF_EDGE_PORTS` read from tunnel.env on every named start (supervisor, watch, restart-ready); falls back to 7844–7847 (logged) if the p22b forwarder isn't listening | `p22b-selftest.sh` (kill/start, restart-ready, fallback, rollback) |
| P1-4 ambiguous supervisor check | `supervisor.sh` checks each forwarder by its own listening ports, own pidfile, own script | `p22b-selftest.sh` (either one killed → respawned); a610de3's `pgrep` returns 0 with only the live 7844 forwarder running |
| P2-1 zombie retries | ClientHello consumed, FIN detected with `recv()==b''`; ≤32 held clients | `test_p2_1_stop_when_client_gone` (a610de3: 4 CONNECTs after close), `test_p2_1_concurrency_cap` |
| P2-2 budget vs holes | No long budget any more: hold 12 s per dial; long holes are covered by the watch | as P1-2 |
| P2-3 selftest wrote live state | Selftest assigns STATE/SLOG/ALERTS itself and refuses to run otherwise; asserts the real files untouched | alert selftest (a610de3 leaves `tunnel_public_down.state` in a fake ASTRO root; new leaves nothing) |
| P2-4 alert goes nowhere | Claim dropped: the script RECORDS (`TUNNEL_PUBLIC_DOWN`/`UP` lines + state file) and notifies no one; a routine must read it. Stale state after a freeze resets the clock; runs on every named poll when `NAMED_PUBLIC_ALERT=1`; no `curl -k` | alert selftest 5–7 |
| P3-1 `--no-prechecks` | Removed from the named start | `p22b-selftest.sh` |
| P3-2 logging | Per-stream close line (`closed_by=upstream` = mid-stream EOF), one failure summary per port per 10 s naming `200-then-EOF`, own rotating log (5 MB × 3) | `test_p3_2_*` |
| P3-3 per-recv timeout | One monotonic deadline per CONNECT exchange | `test_p3_3_connect_deadline_is_total` |
| P3-4 fails-before on old code | All forwarder tests are black-box (subprocess), run against 0ad4ead, a610de3 and the new file | matrix below |
| P3-5 install over the live file | New file `/usr/local/bin/cf-edge-forward-p22b.py`; `cf-edge-forward.py` reverted byte-for-byte to 0ad4ead (OTA + quick tunnel keep the old code) | `p22b-selftest.sh` |

Mid-stream EOF on an *established* edge connection cannot be replayed (TLS state); it is now logged
(`closed_by=upstream`), and cloudflared's next dial is the one that gets held and replayed.

## Results (QA's measurements, review_p22b_497f230.md §3; table in `qa/p22b-rig/results/qa_497f230_rig_summary.txt`)

QA's independent rig (`harness_v3`: real forwarder files, 4 cloudflared-model connections, 15 s dial deadline, real
per-connection + supervisor backoff, the real `tunnel-ready-watch.sh decide` and the real `probe` at a random phase,
2 s restart cost, private netns). Seconds from the path returning to the first registration; 5 seeds.

| Scenario | B0: 0ad4ead, no watch | **Live today** (0ad4ead + blind watch) median / max | **Full fix** median / max | Mid-hole restarts, live vs fix |
|---|---|---|---|---|
| 200-then-EOF 10 s | – | 5.0 / 9.0 | 2.5 / 9.8 | 0 / 0 |
| 200-then-EOF 20 s | – | 6.3 / 13.8 | 1.5 / 5.3 | 1 / 0 |
| 200-then-EOF 30 s | – | 2.9 / 3.8 | 5.5 / 7.1 | 3 / 0 |
| **200-then-EOF 100 s** | 118.7 / 159.8 (+1 run not recovered) | **22.4 / 26.2** (no-jitter worst 29.0) | **6.1 / 9.0** (no-jitter worst 8.9) | 5 / 0 |
| 200-then-EOF 150 s | – | 6.7 / 18.3 | 0.9 / 7.0 | 5 / 0 |
| 200-then-EOF 600 s (n=1) | – | 0.7 | 9.9 (12 s restart cost: 18.0) | 4 / 0 |
| CONNECT-EOF 100 s (n=3) | – | 20.7 / 23.2 | 7.4 / 9.9 | 3 / 0 |
| CONNECT hangs 100 s (n=3) | – | 2.9 / 4.9 | 10.2 / 10.3 | 3 / 0 |
| 200-then-EOF 5 s | – | 10.0 / 14.0 | 10.0 / 14.1 | 0 / 0 |

**How to read it (corrected):** expect **5–10 s** after the path returns for a long hole, against ~22 s for what is
live today. The "100.5 s before → 3.3 s after" in the previous version of this doc compared against B0 (no watch at
all, not what is live) and used my own, more optimistic rig; QA's numbers above replace it. The fix is bounded (≤ 10.3 s
after the path returns in every 10–600 s scenario at 2 s restart cost) and never restarts mid-hole; the model treats the
live setup's mid-hole restarts as free, but live they cost 63–76 s (Nov 24 21:52, 23:08, 23:49), so live today is
worse than its column. Where it doesn't help: 5 s holes (cloudflared's own backoff dominates) and a CONNECT that hangs
instead of EOFing (the fix waits for probe cadence + 3 s grace + restart: ~10 s).

Other verified facts (QA): `--retries 2` on the real 2026.11.1 binary: max gap between dials 3.82 s vs 26.08 s
default; dark egress: 0 restarts in 300 s on the real watch loop, restart 3.5–5.7 s after the path returns; no FD or
memory leak under 200 clients (74 FDs vs 407, 1,920 vs 17,801 CONNECTs during a 100 s hole); old forwarder
byte-identical to 0ad4ead. Load on 8791 while dark: probes ≤ 2 CONNECTs per 5 s, a held dial ≤ ~6 CONNECTs per 12 s
(~1.2 CONNECT/s for 4 connections; about 8× today's rate, acceptable per QA). My own earlier rig tables stay in
`qa/p22b-rig/results/rig*.txt` for reference only.

**Tests at this commit** (`qa/p22b-rig/results/final-tests-r4.log`; rounds 2–3 in `final-tests-r2.log`, `-r3.log`): see the totals
at the end of that log. QA's round-3 repros (`gate/race*.sh`, `watchloop/scenario.sh PRE=0 LAG=12`, deploy X2–X5) are
run there against 89899da (before) and this commit (after).

## Deploy (needs Justin's explicit OK; one ~2–12 s public blip in step 4)

Every step is one command of `deploy/box/named-tunnel/p22b-deploy.sh` (tested end to end by
`qa/p22b-deploy-selftest.sh` against a temp copy of the 0ad4ead scripts). Each is idempotent and stops non-zero at
the first thing that is not as expected; **do not continue past a STOP**. No step uses `pkill`; every kill is a
pidfile kill after a command-line check. Run from the branch worktree; `L=/workspace/astro/repo/deploy/box` is live.

```bash
D=/workspace/astro/repo-p22b/deploy/box/named-tunnel/p22b-deploy.sh
$D backup              # 0. no downtime. $A/named-tunnel/p22b-rollback-<ts>/: live scripts + manifest (present/absent),
                       #    tunnel.env, tunnel_recover.state, old-forwarder sha256, pid snapshot, git HEAD + status.
                       #    Rerun keeps it only while live files are still the backed-up or the new ones.
$D install             # 1. no downtime. Stage 6 files in $L/.p22b-new/, mv each into $L (atomic), install
                       #    /usr/local/bin/cf-edge-forward-p22b.py (sudo -n only if needed). Keys unset: same decisions.
$D probe-gate          # 2a. HARD GATE, <= 2 CONNECTs through 8791. Must print "up ... first_byte=0x16" (or 0x15).
                       #     If it STOPs: do not deploy; the edge does not answer the probe, so the watch would hold.
$D fwd-start           # 2b. no downtime. Starts the p22b forwarder on 7854-7857 via the supervisor's own code;
                       #     pidfile only once that pid owns all 4 ports. No-op if already up.
$D restart-supervisor  # 3. no tunnel downtime. REFUSES (changes nothing) while a test-leftover sweep runs; rerun
                       #    later or with SWEEP_WAIT=900. Checked kill of supervisor + watch, start-supervisor.sh with
                       #    SKIP_SWEEP=1 (no sweep on this restart), starts the new watch at once and waits (<= 120 s,
                       #    normally ~3 s) for its "READY_WATCH started". Keys still off: 0ad4ead decisions.
$D cutover             # 4. THE BLIP, back to back: gates (probe up, /ready 200, new watch running, forwarder up),
                       #    THEN the 4 keys into tunnel.env (NAMED_CF_EDGE_PORTS=7854,..,7857 NAMED_CF_RETRIES=2
                       #    NAMED_PATH_PROBE=1 NAMED_PUBLIC_ALERT=1; replace-or-add, temp file + mv), THEN at once ONE
                       #    restart-ready onto 7854-7857 with --retries 2, then smoke. A failed gate sets no key.
                       #    Rerun = "already cut over", no restart.
$D smoke               # 5. read-only: cloudflared cmdline (p22b ports, --retries 2, no --no-prechecks), forwarder
                       #    pidfile owns 7854-7857, /ready, old forwarder sha256 unchanged, live checkout HEAD unchanged.
```

(`env-on` is no longer a separate step: on its own it refuses. QA NEW-3: between a separate env-on and cutover, any
restart by the old watch or supervisor would have cut over without the gates.)

Also check by hand after step 5: public `/api/health` 200; `readyConnections: 4`; `cf-edge-forward-p22b.log` has
`listening on` lines and no `config:` lines; supervisor.log has the new watch's `started` line and, within a few
minutes, no `WARNING probe said DOWN twice … while /ready stayed 200`; OTA (8893) and Riftkeepers (8466) cloudflareds
still on 7844. **Sweep note (R3-3):** the deploy's supervisor restart skips the once-per-start test-leftover sweep, so
leftovers of crashed test runs are not swept until the next supervisor start (box restart, `rollback-full`, or a manual
restart).

**Expected downtime:** steps 0–3 none. Step 4: one named restart; live healthy restarts took 1–3 s to 4
registrations, up to ~11 s including shutdown: budget 2–12 s of public 530. If the path goes dark during step 4 the
tunnel waits for it, and the new watch restarts it ~3–8 s after it returns.

## Rollback

```bash
$D rollback-fast   # < 1 min, one 2-12 s blip. Removes the 4 keys (tunnel.env then equals the backup; reported),
                   # one restart-ready back to 7844-7847 with default retries (skipped if it already runs there),
                   # checked kill of the p22b forwarder (TERM, <=5 s, KILL, verify), pidfile removed, 7854-7857
                   # verified free. The new scripts stay but with the keys unset they decide exactly like 0ad4ead
                   # (only the kill is the verified one).
$D rollback-full   # Refuses (changes nothing) while a test-leftover sweep runs. rollback-fast, then every script
                   # restored from the backup and sha256-checked against it; files that did not exist before
                   # (tunnel-public-alert.sh, cf-edge-forward-p22b.py in the repo and in /usr/local/bin) removed;
                   # cf-edge-forward-p22b.{log*,stdout.log,pid} and tunnel_public_down.state removed; then
                   # restart-supervisor (as step 3, BUT the restored 0ad4ead supervisor.sh has no SKIP_SWEEP:
                   # it RUNS the live test-leftover sweep, up to ~900 s; never two at once, the sweep guard runs
                   # first; R3-3); then the backup pointer is retired (p22b-backup.path ->
                   # p22b-backup.path.used-<ts>) so a later deploy takes a fresh backup. Rerun: "already rolled back".
                   # Left on purpose: the backup dir and supervisor.log lines.
```

`/usr/local/bin/cf-edge-forward.py`, the 7844 forwarder, OTA and Riftkeepers are never touched by deploy or rollback.

## What this does not fix

- Box freezes / host VM-fork pauses (Nov 27: 20–50 min gaps; 08:50–09:18 the box logged nothing). Nothing in the box
  can shorten them; the fix only makes sure recovery starts within ~5–8 s of the box and path coming back.
- One connector behind one egress. Options outside this branch: ask the platform whether the `direct` egress route or
  the `0.0.0.0:8790` listener can carry CONNECT to `*.argotunnel.com:7844` (second path); a second connector off this
  box (separate project). Not probed, per the hold.
- The alert only records; something outside the box (e.g. the star-party-tunnel-watch routine) must read
  `tunnel_public_down.state` / `TUNNEL_PUBLIC_DOWN` to notify anyone.
