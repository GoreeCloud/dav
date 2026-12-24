#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the development image, check it from the inside and scan it.
# Usage: check-image.sh <wheel-folder> <base-image@sha256:digest> <tag> <new-output-folder>
# Nothing is published, and no port is opened.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
wheels=$(cd "$1" && pwd); base=$2; tag=$3; out=$4
case "$base" in *@sha256:*) ;; *) echo "name the base image by digest" >&2; exit 2;; esac
[ ! -e "$out" ] || { echo "output folder already exists" >&2; exit 2; }
umask 077
mkdir -p "$out/context/wheelhouse"
out=$(cd "$out" && pwd)
cp "$here"/{Dockerfile,radicale.conf,requirements-runtime.txt,.dockerignore} "$out/context/"
python3 - "$here/runtime-wheel-manifest.json" "$wheels" "$out/context/wheelhouse" <<'PY'
import hashlib, json, pathlib, shutil, sys
manifest, source, target = map(pathlib.Path, sys.argv[1:])
for row in json.loads(manifest.read_text()):
    wheel = source / row["wheel"]
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() == row["sha256"], row["wheel"]
    shutil.copyfile(wheel, target / row["wheel"])
PY
docker buildx build --load --no-cache --provenance=false --build-arg BASE_IMAGE="$base" \
  --tag "$tag" "$out/context" > "$out/build.log" 2>&1
docker image inspect "$tag" --format '{{.Id}} {{.Size}}' | tee "$out/image.txt"
docker run --rm --interactive --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --pids-limit 64 --memory 256m \
  --tmpfs /var/lib/goreecloud-dav:rw,noexec,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=16m \
  --entrypoint /opt/dav/bin/python "$tag" - < "$here/runtime-smoke.py" 2> "$out/server.log" | tee "$out/smoke.log"
trivy image --quiet --scanners vuln,secret --list-all-pkgs --format json --output "$out/scan.json" "$tag"
python3 - "$out/scan.json" <<'PY'
import collections, json, sys
results = json.load(open(sys.argv[1])).get("Results") or []
found = [v for r in results for v in r.get("Vulnerabilities") or []]
secrets = sum(len(r.get("Secrets") or []) for r in results)
seen = {r["Class"]: len(r.get("Packages") or []) for r in results if r.get("Packages")}
print("packages seen:", seen)
# A scan that saw no packages would also report no findings.
assert seen.get("os-pkgs", 0) >= 15 and seen.get("lang-pkgs", 0) >= 8, "scan is incomplete"
print("findings:", dict(collections.Counter(v["Severity"] for v in found)) or "none", "secrets:", secrets)
for v in found: print(v["Severity"], v["PkgName"], v["InstalledVersion"], v["VulnerabilityID"], "fixed in", v.get("FixedVersion") or "none")
sys.exit(any(v["Severity"] in ("CRITICAL", "HIGH") for v in found) or secrets > 0)
PY
