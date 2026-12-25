#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs a command again, up to six times, but only when a library server refused a download
# because of too many requests. Every other failure, such as a failed test, counts at once.
# Usage: patient.sh <command> [argument ...]
set -uo pipefail
log=$(mktemp); trap 'rm -f "$log"' EXIT
for wait in 30 60 120 180 240 0; do
  "$@" 2>&1 | tee "$log"
  code=${PIPESTATUS[0]}
  [ "$code" = 0 ] && exit 0
  # A test that ran and failed is never tried again, whatever else happened.
  grep -q 'There were failing tests' "$log" && exit "$code"
  grep -q 'Received status code 429 from server' "$log" || exit "$code"
  [ "$wait" = 0 ] && exit "$code"
  echo "The library server refused a download. Trying again in $wait seconds."
  sleep "$wait"
done
