#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Get the parts of DAVx5 that DAV Connect reuses, with our changes.
# Usage: prepare.sh   (writes apps/connect/synctools and apps/connect/davx5, replaces them when they are there)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
connect=$(cd "$here/../.." && pwd)/apps/connect
field() { sed -n "s/^$1=//p" "$here/upstream.txt"; }
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
git init --quiet "$work/davx5"
git -C "$work/davx5" fetch --quiet --depth 1 "$(field repository)" "$(field revision)"
mkdir "$work/out"
# Git checks the contents against the revision, which is a checksum of all of it.
git -C "$work/davx5" archive "$(field revision)" synctools core/src/test/resources/robolectric.properties LICENSE AUTHORS \
  $(cat "$here/engine.files") | tar -x -C "$work/out"
# This test setting is a link into a part that we do not take.
cp --remove-destination "$work/out/core/src/test/resources/robolectric.properties" "$work/out/synctools/src/test/resources/"
test -z "$(find "$work/out/synctools" -type l)"
patch --quiet --fuzz=0 -p1 -d "$work/out" < "$here/synctools.patch"
patch --quiet --fuzz=0 -p1 -d "$work/out" < "$here/engine.patch"
rm -r "$work/out/core/src/test/resources"
cp "$work/out/LICENSE" "$work/out/AUTHORS" "$work/out/synctools/"
mv "$work/out/LICENSE" "$work/out/AUTHORS" "$work/out/core/"
cp "$here/synctools.build.gradle.kts" "$work/out/synctools/build.gradle.kts"
rm -rf "$connect/synctools" "$connect/davx5"
mv "$work/out/synctools" "$connect/synctools"
mv "$work/out/core" "$connect/davx5"
echo "the reused parts of DAVx5 $(field tag), with our changes"
