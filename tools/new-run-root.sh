#!/usr/bin/env bash

set -euo pipefail

show_help() {
  cat <<'EOF'
Usage: new-run-root.sh --campaign <slug> [--stamp <YYYYMMDDTHHMMSSZ>]
                       [--dry-run]

Create a new global sequence-stamped artifact run root under
project-state/artifacts/ with the canonical logs/ subdirectory.

Options:
  --campaign <slug>   Campaign slug (lowercase letters, digits, hyphens).
  --stamp <stamp>     UTC stamp; default is the current time in
                      YYYYMMDDTHHMMSSZ form.
  --dry-run           Print the target path without creating anything.
  -h, --help          Show this help.
EOF
}

usage_error() {
  show_help >&2
  exit 2
}

campaign=
stamp=
dry_run=0
canonical_subdirs=(logs)

while [[ $# -gt 0 ]]; do
  case $1 in
    --campaign)
      shift
      [[ $# -gt 0 ]] || usage_error
      campaign=$1
      ;;
    --stamp)
      shift
      [[ $# -gt 0 ]] || usage_error
      stamp=$1
      ;;
    --dry-run)
      dry_run=1
      ;;
    -h|--help)
      show_help
      exit 0
      ;;
    --)
      shift
      break
      ;;
    -*)
      usage_error
      ;;
    *)
      usage_error
      ;;
  esac
  shift
done

[[ $# -eq 0 ]] || usage_error
[[ -n "$campaign" ]] || usage_error

if [[ ! "$campaign" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]]; then
  echo "error: campaign must match ^[a-z0-9]+(-[a-z0-9]+)*$" >&2
  exit 2
fi

if [[ -z "$stamp" ]]; then
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
fi

if [[ ! "$stamp" =~ ^[0-9]{8}T[0-9]{6}Z$ ]]; then
  echo "error: stamp must be UTC YYYYMMDDTHHMMSSZ" >&2
  exit 2
fi

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo_root=$(cd "$script_dir/.." && pwd)
artifacts_root=${ARTIFACTS_ROOT:-"$repo_root/project-state/artifacts"}

if [[ ! -d "$artifacts_root" ]]; then
  echo "error: artifacts root not found: $artifacts_root" >&2
  exit 1
fi

shopt -s nullglob

max_seq=0
for entry in "$artifacts_root"/*/; do
  base=${entry%/}
  base=${base##*/}
  if [[ "$base" == "$campaign-$stamp" ]] ||
     { [[ "$base" =~ ^[0-9]{4,}- ]] && [[ "$base" == *"-$campaign-$stamp" ]]; }; then
    echo "error: run root already exists for campaign '$campaign' and stamp '$stamp'" >&2
    exit 1
  fi
  if [[ "$base" =~ ^([0-9]{4,})- ]]; then
    seq_num=$((10#${BASH_REMATCH[1]}))
    if (( seq_num > max_seq )); then
      max_seq=$seq_num
    fi
  fi
done

next_seq=$((max_seq + 1))
printf -v seq_padded '%04d' "$next_seq"
target="$artifacts_root/$seq_padded-$campaign-$stamp"

if [[ -e "$target" ]]; then
  echo "error: target already exists: $target" >&2
  exit 1
fi

printf '%s\n' "$target"

if (( dry_run )); then
  exit 0
fi

mkdir "$target"
for subdir in "${canonical_subdirs[@]}"; do
  mkdir "$target/$subdir"
done
