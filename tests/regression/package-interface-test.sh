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
output=$(python3 "$package" source --out-dir "$work/source" 2>&1)
status=$?
set -e
[[ "$status" -eq 3 ]] || check_fail "source stub returned $status, expected 3"
[[ "$output" == *"implemented in Step 01"* ]] ||
  check_fail "source stub did not identify Step 01"
[[ ! -e "$work/source" ]] || check_fail "source stub created output"

set +e
output=$(python3 "$package" build --target linux-amd64 \
  --source-dir "$work/source" 2>&1)
status=$?
set -e
[[ "$status" -eq 3 ]] || check_fail "build stub returned $status, expected 3"
[[ "$output" == *"implemented in Step 02"* ]] ||
  check_fail "build stub did not identify Step 02"

if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
printf 'RESULT: package interface regression passed\n'
