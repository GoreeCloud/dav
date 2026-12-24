#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Prepare everything the tests need in one new folder.
# Usage: ci/setup.sh <new-folder>      Needs Python 3.12 on 64-bit Linux, git and network access.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
work=$1
[ ! -e "$work" ] || { echo "folder already exists: $work" >&2; exit 2; }
mkdir -p "$work/wheels"
work=$(cd "$work" && pwd)
field() { sed -n "s/^$1=//p" "$root/imports/radicale/upstream.txt"; }

# Every download is checked against a checksum in this repository.
python3 -m venv "$work/build"
"$work/build/bin/pip" install --quiet --require-hashes --only-binary :all: -r "$root/requirements/build.txt"
"$work/build/bin/pip" download --quiet --require-hashes --only-binary :all: --no-deps \
  -d "$work/wheels" -r "$root/requirements/test.txt"

git init --quiet "$work/radicale"
git -C "$work/radicale" fetch --quiet --depth 1 "$(field repository)" "$(field revision)"
"$root/imports/radicale/prepare.sh" "$work/radicale" "$work/engine" "$work/build/bin/python"
cp "$work"/engine/dist/*.whl "$work/wheels/"
python3 - "$root/deploy/container/runtime-wheel-manifest.json" "$work/wheels" <<'PY'
import hashlib, json, pathlib, sys
for row in json.load(open(sys.argv[1])):
    found = hashlib.sha256((pathlib.Path(sys.argv[2]) / row["wheel"]).read_bytes()).hexdigest()
    if found != row["sha256"]:
        sys.exit(f"{row['wheel']}: expected {row['sha256']}, got {found}")
print("the engine and its libraries match their recorded checksums")
PY
python3 -m venv "$work/test"
"$work/test/bin/pip" install --quiet --no-index --no-deps "$work"/wheels/*.whl
"$work/test/bin/pip" check
