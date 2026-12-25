#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Get the part of DAVx5 that DAV Connect reuses, with our changes.
# Usage: prepare.sh   (writes apps/connect/synctools, replaces it when it is there)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
target=$(cd "$here/../.." && pwd)/apps/connect/synctools
field() { sed -n "s/^$1=//p" "$here/upstream.txt"; }
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
git init --quiet "$work/davx5"
git -C "$work/davx5" fetch --quiet --depth 1 "$(field repository)" "$(field revision)"
mkdir "$work/out"
# Git checks the contents against the revision, which is a checksum of all of it.
git -C "$work/davx5" archive "$(field revision)" synctools core/src/test/resources/robolectric.properties LICENSE AUTHORS \
  | tar -x -C "$work/out"
# This test setting is a link into a part that we do not take.
cp --remove-destination "$work/out/core/src/test/resources/robolectric.properties" "$work/out/synctools/src/test/resources/"
test -z "$(find "$work/out/synctools" -type l)"
patch --quiet --fuzz=0 -p1 -d "$work/out" < "$here/synctools.patch"
mv "$work/out/LICENSE" "$work/out/AUTHORS" "$work/out/synctools/"
cp "$here/synctools.build.gradle.kts" "$work/out/synctools/build.gradle.kts"
rm -rf "$target" && mv "$work/out/synctools" "$target"
echo "synctools of DAVx5 $(field tag), with our changes"
