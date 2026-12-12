#!/bin/sh
set -eu
[ $# -eq 2 ] || { echo "usage: snapshot.sh <repo_dir> <out_dir>" >&2; exit 2; }
tools=$(cd "$(dirname "$0")" && pwd)
out=$(mkdir -p "$2" && cd "$2" && pwd)
cd "$1"
cp "$tools/snapshot_pages.py" MMM/zz_snapshot_tmp.py
trap 'rm -f MMM/zz_snapshot_tmp.py' EXIT
rm -rf "$out"
SNAPSHOT_OUT="$out" python3 manage.py test MMM.zz_snapshot_tmp 2>&1 | tail -15 | grep -v "^System\|^Found\|^Destroying" || true
