# Automatic end-of-test cleanup (Star Party)

Standing rule from Justin (Nov 23 2026): **no test run leaves data behind, pass or fail, and nobody deletes anything
by hand.** Every harness in this box uses this library.

## How it works

1. A run opens a **registry** (`/workspace/astro/testruns/<id>.jsonl`, owner pid + its start time).
2. As it creates things, it registers them: test accounts, compose projects, containers, processes, temp paths.
3. On exit (pass, fail, Ctrl-C, SIGTERM, timeout) the trap/finalizer runs `testclean.py finish`, which removes
   exactly the registered items, verifies each is gone, and writes `/workspace/astro/testruns/done/<id>.json`.
4. If the run is SIGKILLed or the box freezes/restarts, the registry stays. `testclean.py sweep` (run once at every
   supervisor start, or by hand) finishes every registry whose owner process is gone. Registries of runs that are
   still alive are never touched. A missing owner start time counts as dead (`proc_start` of an exited pid is also
   None, which must not match). `new` refuses an owner pid that is not running.

## What gets removed and how it is matched (allowlist only)

| item | how it is removed | match |
|---|---|---|
| `account` (email, api) | `DELETE /api/admin/parties/{id}?confirm_host_email=` for each party it hosts, then `DELETE /api/admin/users/{id}?confirm_email=` (box-local; a tunnel URL is mapped to 127.0.0.1:8741). Then engine stack dirs whose party was deleted, or with no party and only deleted members, via `DELETE /api/admin/stacks/{id}`; then that user's `spool/upload-N.part` / `sub-N.fits`. Verified: user row gone, stack dirs gone. | email must be `^[a-z0-9._+-]+@example\.com$`; the server also refuses non-test hosts/members |
| `compose` (project, files) | `docker compose -p P down -v --remove-orphans`, then anything still labelled with that project (containers, volumes, networks) | project `sptest`, `sptest-*` or `tc-*` only |
| `container` (name) | `docker rm -f -v` | any name except `repo-*` |
| `pid` (pid, start) | SIGTERM the process tree, then SIGKILL | same pid AND same start time (no pid reuse) |
| `path` (path, contents_only) | rm -rf (sudo for root-owned docker files); `contents_only` keeps a bind-mount dir | under `/tmp`, `/var/tmp`, `testapi-data/`, `testruns/`, `tc-tmp/`, 2+ levels under `bigsim/ qa/ qa3/ qa4/ mem/`, or QA's `/workspace/reviewer/starparty/run-*/(data|pgdata)` |

The sweep also removes **@example.com accounts on the live api older than 12 h that no running test claims**
(admin API, same guards). It only *reports* (never deletes) unclaimed look-alikes such as a running `sptest` project
or a non-empty `testapi-data` with no registry.

## Live vs throwaway targets (QA feedback round, 2026-11-23 15:05 UTC)

The id guards (user 4, party 3, stack `fc32ed885bdb`, any stack with member 4) apply when the account's target is
**LIVE**. Live is decided positively, and any doubt counts as live:

- api: port 8741, a tunnel URL, or a listener whose process/container belongs to the live stack (a `repo-*` container,
  a cmdline that mentions 8741, a `DATABASE_URL` on :5433/`repo-db`/`@db:`, a DATA_DIR under live data, or a process
  that can see `fc32ed885bdb`). A port nobody listens on isn't live, but a listener that can't be identified is.
- db: no `db` given (so the default lookup is the live DB), `repo-db-1`, port 5433, or any container/process that
  fails the checks above.
- A throwaway rig (your own api + your own Postgres, e.g. 28741/28432) **may** clean its own users/parties 3/4.
  `justin.l.belanger@gmail.com` and every non-@example.com email stay refused everywhere, live or not.
- Check: `testclean.py check api URL`, `check db pg:127.0.0.1:PORT`.

**Gone means done.** If an account's api is unreachable and its target is verifiably gone (api port closed, db
container absent or pg port closed, and its data dir gone or covered by a path in the same registry), it is recorded
as cleaned rather than as a leftover, so `sweep` stops retrying. 8741 and a missing db are never "gone".
If a party or user could not be deleted (timeout or refusal) but the same finish then removes that target's db/data
dir and the api port is closed, the leftover is re-checked and recorded as gone.
`testclean.py finish REG --note "..."` archives a registry by hand with a note.

## Two runs in the same dirs

- `tc_begin LABEL [DIR...]` (`new --dirs`): before the new run starts it finishes every **dead-owner** registry
  that claims paths inside those dirs, so stale state is cleared first.
- Each registered path gets a `.tc-owner` marker (`{"id","started"}`). When a registry is finished, it skips any
  item that a still-running or later-started registry also claims, or whose marker names a newer run. A stale
  registry can't delete a newer run's data. A path, container or compose project left alone because of such a claim
  is counted as a leftover if it still exists, so the registry stays open instead of reporting ok with 0 leftovers.

## Host-run Postgres

Before deleting a registered path, the cleaner looks for `postmaster.pid` up to 2 levels deep. If that postgres is
running and is verified as that dir (the pid file's data dir and the process cwd both equal the dir), it runs
`pg_ctl -D <dir> stop -m fast` (pg_ctl from the running binary's dir), falls back to SIGTERM to that verified pid,
and waits up to 30 s. A pid that isn't a running postgres is treated as stale. An unverified or still-running
postmaster leaves its dir in place and is reported as a leftover. A live pgdata dir is never deleted. So QA can go
back to host Postgres: just register `$RUN/pgdata`.

## Declared allowlist roots (`TC_ALLOW_ROOTS`)

`TC_ALLOW_ROOTS="/abs/dir ..." tc_begin LABEL` (`new --allow-root DIR`, repeatable) lets a run register any path
**strictly inside** those dirs. The rules:

- The root must be absolute, not a symlink, and not inside a git tree.
- It can't be or hold anything on the never-touch list, and it can't be `/workspace/astro`, `/workspace/reviewer`,
  `/home/box`, `testruns/`, a worktree, or `/tmp` itself.
- It must be a QA `run-*` dir, a dir under `/tmp`, or a **fresh** dir (missing or empty when the run is declared)
  at least 2 levels under `/workspace`. You can't declare an existing dir that has content, such as
  `/workspace/astro/qa`.
- Each path's realpath and lexical path must both be inside the root, so symlink escapes are refused.
- Roots are stored in the registry header and re-checked at cleanup.
- Check: `testclean.py check root DIR`.

The cleaner also never signals itself or its own ancestors (QA T0).

## Never touched (refused in code; `python3 -m unittest -v test_testclean` proves each refusal)

user 4 / `justin.l.belanger@gmail.com` and any non-@example.com account; party 3; stack `fc32ed885bdb` and any stack
with member 4 (so every Library master Justin uploaded); `/workspace/astro/backups`; `/workspace/astro/data` (live
DB, MinIO, spool) except through the admin API for tagged rows; the live compose project `repo` and `repo-*`
containers; the live uvicorn on 8741, cloudflared, supervisor, edge forwarder, dockerd; `/workspace/astro/repo*`
(every worktree) and anything inside a git tree; `/workspace/reviewer` (QA reports, evidence, rig) except QA's
`run-*` api data dirs; `/workspace/astro/design`, `deploy/`, `STATE.md`; secrets (`/home/box/.secrets`, any
`secrets` path). The real ASIAIR is never contacted.

## Usage

Bash (any script):

```bash
source /workspace/astro/repo/deploy/testclean/tc.sh
tc_begin my-run                       # registry + trap; also exports TMPDIR=<registered temp dir>
tc_compose sptest /workspace/astro/qa/compose.testapi.yml   # TC_COMPOSE_ENV="TEST_SHA=abc" for its env
tc_contents /workspace/astro/testapi-data
tc_account someone@example.com http://127.0.0.1:8751        # default api: live box-local 8741
python3 throttle_proxy.py 18851 8751 2 & tc_pid $!
d=$(tc_mktemp)                        # registered /tmp/sp-test.XXXXXX
tc_run_child node my.e2e.js           # child + its process tree registered; INT/TERM reach the trap at once
```

Any command: `deploy/testclean/tc-run LABEL -- node accept3.e2e.js`.

Node: `const tc = require('/workspace/astro/repo/deploy/testclean/tc.cjs'); tc.account(email, API, {party_ids:[pid]}); tc.pid(child.pid); tc.path(dir)`
(no-op when `TC_REG` is unset). TS/ESM: append `{"kind":"account","email":...,"api":...}` lines to `$TC_REG`.

Python: `sys.path.insert(0, "/workspace/astro/repo/deploy/testclean"); import testclean; testclean.add_item(Path(os.environ["TC_REG"]), "account", {"email": e, "api": API})`.

Backend pytest: `deploy/testclean/sp-pytest.sh <backend dir> [pytest args]` (named, memory-capped, `--network none`
container, registered). The suite's `tests/conftest.py` (branch `test-cleanup`) puts DATA_DIR, TMPDIR and pytest's
tmp_path under one session dir removed at session end, on Ctrl-C and on SIGTERM, and refuses a non-sqlite
DATABASE_URL or a live data dir.

Inspect: `testclean.py sweep --dry-run`, `testclean.py measure` (read-only), `testclean.py check path|email|project|container|stack VALUE`.
Keep a run's data for debugging: `TC_KEEP=1` (then `testclean.py finish <reg>`; the next sweep also cleans it).

## QA rig (/workspace/reviewer/starparty/rig)

In `run_all.sh` (or each `misc*.sh`), right after `set`:

```bash
source /workspace/astro/repo/deploy/testclean/tc.sh
TC_ALLOW_ROOTS="$RUN" tc_begin qa-$SHA "$RUN"   # reclaims a dead earlier run in $RUN first; anything under $RUN may be registered
tc_path $RUN/data ; tc_path $RUN/pgdata          # host pg on pgdata is stopped (pg_ctl -D ... stop -m fast) before removal
tc_container qa-mem-api-$(basename $RUN) ; tc_container qa-sp-asiair-<x>
# for host-run apis/proxies/bridges: tc_pid <pid>
# you can drop your own same-dir reclaim/pkill logic: tc_begin does it, and kill_tree never signals the cleaner's ancestors
```

and in `api_e2e.ts` after signup: append `{"kind":"account","email":E,"api":API,"db":"pg:127.0.0.1:<pgport>"}` to
`$TC_REG` (the `db` lets the cleanup look up user/party ids in your own Postgres). Reports and evidence stay.

Throwaway and rig APIs must start with `ADMIN_PROTECTED_PARTIES=` (empty). The live server leaves this unset, so it
defaults to protecting party 3. That same default applies in every database, including a fresh rig DB, and then a
rig party that happens to get id 3 cannot be deleted (409) until the rig is down. `rig/local_backend.sh` and
`/workspace/astro/qa/compose.testapi.yml` set the empty value. Do not add it to the live `docker-compose.yml`.
