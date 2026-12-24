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
# The container needs other builds of some libraries. The engine is our own wheel:
# the package index has one with the same name and version, but with web pages.
runtime="$root/deploy/container/requirements-runtime.txt"
mkdir "$work/container-wheels"
cp "$work/wheels/radicale-3.9.4-py3-none-any.whl" "$work/container-wheels/"
sed -n 's/^Radicale==3\.9\.4 --hash=sha256:\([0-9a-f]\{64\}\)$/\1  radicale-3.9.4-py3-none-any.whl/p' "$runtime" > "$work/engine.sha256"
(cd "$work/container-wheels" && sha256sum --check --strict "$work/engine.sha256")
grep -v '^Radicale==' "$runtime" > "$work/libraries.txt"
"$work/build/bin/pip" download --quiet --require-hashes --only-binary :all: --no-deps \
  --python-version 3.12 --implementation cp --abi cp312 --abi abi3 --abi none \
  --platform musllinux_1_2_x86_64 --platform any \
  -d "$work/container-wheels" -r "$work/libraries.txt"
echo "the engine and its libraries match their recorded checksums"
python3 -m venv "$work/test"
"$work/test/bin/pip" install --quiet --no-index --no-deps "$work"/wheels/*.whl
"$work/test/bin/pip" check
