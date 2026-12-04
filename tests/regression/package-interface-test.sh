#!/usr/bin/env bash

set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
package="$root/build/package.py"
work=$(mktemp -d)
fail=0

check_fail() {
  printf 'FAIL: %s\n' "$*" >&2
  fail=1
}

python3 "$package" --help >/dev/null 2>&1 ||
  check_fail "top-level help failed"
python3 "$package" source --help >/dev/null 2>&1 ||
  check_fail "source help failed"
python3 "$package" build --help >/dev/null 2>&1 ||
  check_fail "build help failed"
source_help=$(python3 "$package" source --help 2>&1) ||
  check_fail "source help was not readable"
build_help=$(python3 "$package" build --help 2>&1) ||
  check_fail "build help was not readable"
[[ "$source_help" == *"--no-clobber"* ]] ||
  check_fail "source help does not document --no-clobber"
[[ "$build_help" == *"--clean"* ]] ||
  check_fail "build help does not document --clean"

set +e
python3 "$package" source >/dev/null 2>&1
status=$?
set -e
[[ "$status" -eq 2 ]] || check_fail "source without --out-dir returned $status, expected 2"

set +e
python3 "$package" build --target bad --source-dir "$work" >/dev/null 2>&1
status=$?
set -e
[[ "$status" -eq 2 ]] || check_fail "invalid target returned $status, expected 2"

set +e
output=$(python3 "$package" build --target linux-amd64 \
  --source-dir "$work/source" --clean 2>&1)
status=$?
set -e
[[ "$status" -eq 1 ]] || check_fail "amd64 missing-source build returned $status, expected 1"
[[ "$output" == *"source directory not found"* ]] ||
  check_fail "amd64 build did not report the missing source directory"

set +e
output=$(python3 "$package" build --target linux-arm64 \
  --source-dir "$work/source" --clean 2>&1)
status=$?
set -e
[[ "$status" -eq 3 ]] || check_fail "arm64 build stub returned $status, expected 3"
[[ "$output" == *"implemented in Step 03"* ]] ||
  check_fail "arm64 build stub did not identify Step 03"

if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
printf 'RESULT: package interface regression passed\n'
