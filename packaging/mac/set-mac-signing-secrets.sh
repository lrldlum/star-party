#!/bin/bash
# Deprecated. Do not upload Apple certificates or passwords to GitHub.
# The Mac app is built and notarized on Justin's M1. See docs/MAC_LOCAL_BUILD.md.
set +x
set -euo pipefail

echo "Deprecated: this script no longer stores Apple secrets in GitHub." >&2
echo "Build on the M1: bash packaging/mac/build_local.sh" >&2
echo "Sign there: bash packaging/mac/sign_notarize_local.sh" >&2
echo "Guide: docs/MAC_LOCAL_BUILD.md" >&2
exit 1
