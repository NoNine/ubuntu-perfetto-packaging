#!/usr/bin/env bash

set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
package="$root/build/package.py"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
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

[[ "$source_help" == *"--out"* ]] ||
  check_fail "source help does not document --out"
[[ "$source_help" == *"default:"* ]] ||
  check_fail "source help does not document the out/ default"
[[ "$source_help" == *"out/)"* ]] ||
  check_fail "source help does not document the out/ default"
[[ "$source_help" == *"--no-clobber"* ]] ||
  check_fail "source help does not document --no-clobber"
[[ "$source_help" == *"--refresh-source-archive"* ]] ||
  check_fail "source help does not document --refresh-source-archive"
[[ "$source_help" != *"--out-dir"* ]] ||
  check_fail "source help still documents --out-dir"
[[ "$source_help" != *"--archive-path"* ]] ||
  check_fail "source help still documents --archive-path"
[[ "$build_help" == *"--out"* ]] ||
  check_fail "build help does not document --out"
[[ "$build_help" == *"default:"* ]] ||
  check_fail "build help does not document the out/ default"
[[ "$build_help" == *"out/)"* ]] ||
  check_fail "build help does not document the out/ default"
[[ "$build_help" == *"--clean"* ]] ||
  check_fail "build help does not document --clean"
[[ "$build_help" != *"--target"* ]] ||
  check_fail "build help still documents --target"
[[ "$build_help" != *"--source-dir"* ]] ||
  check_fail "build help still documents --source-dir"

set +e
python3 "$package" source --archive-path "$work/archive.tar.gz" \
  >/dev/null 2>&1
status=$?
set -e
[[ "$status" -eq 2 ]] ||
  check_fail "removed --archive-path returned $status, expected 2"

set +e
python3 "$package" build --source-dir "$work/source" >/dev/null 2>&1
status=$?
set -e
[[ "$status" -eq 2 ]] ||
  check_fail "removed --source-dir returned $status, expected 2"

set +e
python3 "$package" build --target linux-amd64 --out "$work/custom" \
  >/dev/null 2>&1
status=$?
set -e
[[ "$status" -eq 2 ]] ||
  check_fail "removed --target returned $status, expected 2"

set +e
output=$(python3 "$package" build --out "$work/custom" --clean 2>&1)
status=$?
set -e
[[ "$status" -eq 1 ]] ||
  check_fail "custom-root missing-source build returned $status, expected 1"
[[ "$output" == *"$work/custom/debian-source"* ]] ||
  check_fail "custom --out did not derive debian-source/input"

mkdir "$work/default-cwd"
set +e
output=$(
  cd "$work/default-cwd" &&
    python3 "$package" build --clean 2>&1
)
status=$?
set -e
[[ "$status" -eq 1 ]] ||
  check_fail "default-root missing-source build returned $status, expected 1"
[[ "$output" == *"$work/default-cwd/out/debian-source"* ]] ||
  check_fail "the default out/ root was not resolved from the current directory"

if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
printf 'RESULT: package interface regression passed\n'
