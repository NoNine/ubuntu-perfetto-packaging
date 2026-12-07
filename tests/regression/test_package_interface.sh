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
[[ "$source_help" == *"--archive-path"* ]] ||
  check_fail "source help does not document --archive-path"
[[ "$source_help" == *"--refresh-source-archive"* ]] ||
  check_fail "source help does not document --refresh-source-archive"
[[ "$build_help" == *"--clean"* ]] ||
  check_fail "build help does not document --clean"

set +e
python3 "$package" source >/dev/null 2>&1
status=$?
set -e
[[ "$status" -eq 2 ]] || check_fail "source without --out-dir returned $status, expected 2"

set +e
python3 "$package" source --out-dir "$work/source" \
  --archive-path "$work/archive.tar.gz" --refresh-source-archive \
  >/dev/null 2>&1
status=$?
set -e
[[ "$status" -eq 2 ]] ||
  check_fail "conflicting source archive options returned $status, expected 2"

printf 'not the pinned archive\n' >"$work/archive.tar.gz"
set +e
output=$(python3 "$package" source --out-dir "$work/source" \
  --archive-path "$work/archive.tar.gz" 2>&1)
status=$?
set -e
[[ "$status" -eq 1 ]] ||
  check_fail "invalid explicit archive returned $status, expected 1"
[[ "$output" == *"upstream archive size mismatch"* ]] ||
  check_fail "invalid explicit archive was not identity-checked"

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
[[ "$status" -eq 1 ]] || check_fail "arm64 missing-source build returned $status, expected 1"
[[ "$output" == *"source directory not found"* ]] ||
  check_fail "arm64 build did not report the missing source directory"

if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
printf 'RESULT: package interface regression passed\n'
