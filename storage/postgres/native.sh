#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
image='postgres@sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d'
docker image inspect "$image" >/dev/null
umask 077
root=$(mktemp -d /tmp/dav-native-fixture.XXXXXXXX)
cid=
cleanup() {
  if [[ -n "$cid" ]]; then docker rm -f -v "$cid" >/dev/null; fi
  # This directory belongs exclusively to this synthetic fixture.
  rm -rf -- "$root"
}
trap cleanup EXIT
mkdir "$root/socket"
chmod 0777 "$root/socket"
name="dav-native-fixture-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
cid=$(docker run -d --pull never --name "$name" --network none --memory 512m --cpus 1 --pids-limit 128 --security-opt no-new-privileges --mount "type=bind,src=$root/socket,dst=/fixture-socket" --env POSTGRES_HOST_AUTH_METHOD=trust --env POSTGRES_DB=dav_fixture "$image" -c listen_addresses='' -c unix_socket_directories=/var/run/postgresql,/fixture-socket)
for _ in {1..60}; do
  if docker exec "$cid" sh -c 'test "$(cat /proc/1/comm)" = postgres' && docker exec "$cid" psql -X -U postgres -d dav_fixture -Atqc 'SELECT 1' >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$cid" sh -c 'test "$(cat /proc/1/comm)" = postgres'
docker exec -i "$cid" psql -X -v ON_ERROR_STOP=1 -U postgres -d dav_fixture < storage/postgres/schema.sql
cargo run --locked --offline -p goreecloud-dav-postgres --example parity -- "$root"
