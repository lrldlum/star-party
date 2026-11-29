# CI

GitHub Actions does not run on push or on pull request. Billing is off, and
Justin's decision is that it stays that way. Every workflow
(`.github/workflows/ci.yml`, `windows.yml`, `metal-tests.yml`) starts only
by manual dispatch (`workflow_dispatch`) or on a tag named `v*` or
`host-alpha-*`. Do not put `push` branch triggers or `pull_request` triggers
back.

A merge into `host-app-alpha` is gated on all of these, with the results
written in the pull request:

- `pytest host backend` passes on the agent VM (`CI=true`, the host
  requirements, Playwright Chromium, impacket, pytest 9.2.0).
- The same `pytest host backend` passes on the box.
- The QA gate passes.

`windows.yml` runs only by manual dispatch (or one of those tags). Windows
is verified on Justin's laptop with `run_tests_windows.bat`, not by a pull
request workflow.
