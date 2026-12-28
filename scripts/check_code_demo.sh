#!/usr/bin/env bash
# Read only: a PASS or FAIL line for each thing the code demo needs; exit 1 on any FAIL.
# The checks are in check_code_demo.py. Export RT_CODE_TEST_IMAGE first.
set -euo pipefail

exec uv run "$(cd "$(dirname "$0")" && pwd)/check_code_demo.py"
