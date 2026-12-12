#!/bin/sh
set -eu
[ $# -ge 3 ] || { echo "usage: cmp.sh <repo_dir> <before_dir> <after_dir> [--known]" >&2; exit 2; }
tools=$(cd "$(dirname "$0")" && pwd)
repo=$1 before=$2 after=$3
shift 3
"$tools/snapshot.sh" "$repo" "$after"
python3 "$tools/htmlcompare.py" "$before" "$after" "$@"
