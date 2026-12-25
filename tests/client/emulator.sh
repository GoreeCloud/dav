#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs the tests of DAV Connect that need a real Android, on an emulator that it starts and removes.
# Usage: for_connect.py <python> emulator.sh <engine-test.apk> [<app.apk> <app-test.apk> <folder for pictures>]
# Needs ANDROID_HOME, and KVM.
set -euo pipefail
image="system-images;android-36;google_apis;x86_64"
tools=$ANDROID_HOME/cmdline-tools/latest/bin
export ANDROID_AVD_HOME; ANDROID_AVD_HOME=$(mktemp -d)
adb=$ANDROID_HOME/platform-tools/adb
log=$ANDROID_AVD_HOME/emulator.log
stop() { "$adb" -s emulator-5554 emu kill >/dev/null 2>&1 || true; wait || true; rm -rf "$ANDROID_AVD_HOME"; }
trap stop EXIT
(set +o pipefail; yes | "$tools/sdkmanager" --install emulator platform-tools "$image" >/dev/null)
echo no | "$tools/avdmanager" --silent create avd --name dav --package "$image" --device pixel_6
"$ANDROID_HOME/emulator/emulator" -avd dav -port 5554 -no-window -no-audio -no-boot-anim -no-snapshot -no-metrics \
  -gpu swiftshader_indirect -memory 3072 >"$log" 2>&1 &
on() { "$adb" -s emulator-5554 "$@"; }
for _ in $(seq 150); do
  [ "$(on shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ] && break
  kill -0 $! || { cat "$log"; exit 1; }
  sleep 2
done
[ "$(on shell getprop sys.boot_completed | tr -d '\r')" = 1 ] || { cat "$log"; exit 1; }
# The calendar and contacts start a little later.
for uri in content://com.android.calendar/calendars content://com.android.contacts/raw_contacts; do
  for _ in $(seq 60); do on shell content query --uri "$uri" 2>&1 | grep -qE '^(Row|No result)' && break; sleep 2; done
done
on reverse "tcp:$DAV_TEST_PORT" "tcp:$DAV_TEST_PORT"
failed=0
# Usage: tests <name> <package of the tests>
tests() {
  local out passed wanted
  on logcat -c
  out=$(on shell am instrument -w -r -e dav "$DAV_TEST_PLAIN" "$2/androidx.test.runner.AndroidJUnitRunner" | tr -d '\r')
  grep -vE 'INSTRUMENTATION_STATUS: (id|stream|current|numtests)|^$' <<<"$out" || true
  passed=$(grep -cx 'INSTRUMENTATION_STATUS_CODE: 0' <<<"$out" || true)
  wanted=$(grep -m1 -oP 'numtests=\K\d+' <<<"$out" || echo none)
  echo "$1: $passed of $wanted tests on Android passed"
  if [ "$passed" != "$wanted" ] || ! grep -qx 'INSTRUMENTATION_CODE: -1' <<<"$out"; then
    on logcat -d TestRunner:E AndroidRuntime:E '*:S' | tail -80
    failed=1
  fi
}
on install -t -g "$1"
tests engine com.goreecloud.dav.connect.engine.test
if [ $# -gt 1 ]; then
  on install -t -g "$2"
  on install -t -g "$3"
  tests app com.goreecloud.dav.connect.dev.test
  mkdir -p "$4"
  on pull /sdcard/Android/data/com.goreecloud.dav.connect.dev/files/pictures/. "$4" >/dev/null || true
fi
exit $failed
