# CI

GitHub Actions does not run on push or on pull_request. Billing is off, and
Justin's decision is that it stays that way. `.github/workflows/ci.yml`, `windows.yml`, and `metal-tests.yml` start only
by manual dispatch (`workflow_dispatch`) or on a tag named `v*` or
`host-alpha-*`. `mac.yml` starts only by manual dispatch: a macOS runner
costs ten times a Linux minute, so a tag does not start it. Do not put
branch `push` triggers or `pull_request` triggers back. `windows.yml` runs
only by manual dispatch (or one of those tags). `ci.yml` and
`metal-tests.yml` cancel an older run of the same ref when a newer one
starts.

A merge into `host-app-alpha` counts only when all of the following are in
the pull request. `PASS` and `PASS WITH NOTES` count. CHANGES REQUIRED does not count.

Agent VM, verbatim:

```
CI=true STACK_FAKE_CUPY=1 STARPARTY_PLATFORM=fake RAW_DISK_MIN_FREE_GB=0 pytest host backend -q
```

Box, verbatim (same command, on the box):

```
CI=true STACK_FAKE_CUPY=1 STARPARTY_PLATFORM=fake RAW_DISK_MIN_FREE_GB=0 pytest host backend -q
```

Record passed, skipped, and failed for each. The QA gate verdict is recorded
too. Windows is not verified by a pull request workflow. It is verified on
Justin's laptop with `run_tests_windows.bat`.
