#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs the tests of DAV Connect that need a real Android, on an emulator that it starts and removes.
# Usage: for_connect.py <python> emulator.sh <test.apk>     Needs ANDROID_HOME, and KVM.
set -euo pipefail
apk=$1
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
on install -t -g "$apk"
on logcat -c
out=$(on shell am instrument -w -r -e dav "$DAV_TEST_PLAIN" \
  com.goreecloud.dav.connect.engine.test/androidx.test.runner.AndroidJUnitRunner | tr -d '\r')
grep -vE 'INSTRUMENTATION_STATUS: (id|stream|current|numtests)|^$' <<<"$out" || true
passed=$(grep -cx 'INSTRUMENTATION_STATUS_CODE: 0' <<<"$out" || true)
wanted=$(grep -m1 -oP 'numtests=\K\d+' <<<"$out" || echo none)
echo "$passed of $wanted tests on Android passed"
if [ "$passed" != "$wanted" ] || ! grep -qx 'INSTRUMENTATION_CODE: -1' <<<"$out"; then
  on logcat -d TestRunner:E AndroidRuntime:E '*:S' | tail -80
  exit 1
fi
