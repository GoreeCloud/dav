#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the backend-only Radicale wheel from a pinned upstream checkout.
# Usage: prepare.sh <upstream-git-checkout> <new-output-directory> <python-with-setuptools-and-wheel>
# No network access. The upstream checkout is never changed.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
upstream=$(cd "$1" && pwd); out=$2; python=$3
revision=$(sed -n 's/^revision=//p' "$here/upstream.txt")
[ ! -e "$out" ] || { echo "output directory already exists" >&2; exit 2; }
git -C "$upstream" cat-file -e "$revision^{commit}"
umask 077
mkdir -p "$out/source" "$out/dist"
out=$(cd "$out" && pwd)
git -C "$upstream" archive "$revision" | tar -x -C "$out/source"
cd "$out/source"
# GoreeCloud supplies its own interface, so the upstream web client is left out.
rm -r radicale/web/internal_data radicale/web/internal.py radicale/web/jsconfig.json
patch --quiet --fuzz=0 -p1 < "$here/backend-only.patch"
SOURCE_DATE_EPOCH=$(git -C "$upstream" show -s --format=%ct "$revision")
export SOURCE_DATE_EPOCH
"$python" -c 'from setuptools import build_meta as b; import sys; b.build_wheel(sys.argv[1])' "$out/dist" > "$out/build.log" 2>&1
(cd "$out/dist" && sha256sum ./*.whl)
