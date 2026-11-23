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
   still alive are never touched.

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
tc_begin qa-$SHA
tc_add path path=$RUN/data ; tc_add path path=$RUN/pgdata      # your throwaway api data (allowed: run-*/data, run-*/pgdata)
tc_container qa-mem-api-$(basename $RUN) ; tc_container qa-sp-asiair-<x>
# for host-run apis/proxies/bridges: tc_pid <pid>   (stop pg first or register the pg pid: pg_ctl -D $RUN/pgdata stop)
```

and in `api_e2e.ts` after signup: append `{"kind":"account","email":E,"api":API,"db":"pg:127.0.0.1:<pgport>"}` to
`$TC_REG` (the `db` lets the cleanup look up user/party ids in your own Postgres). Reports and evidence stay.
