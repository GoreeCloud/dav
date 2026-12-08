#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
image='postgres@sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d'
docker image inspect "$image" >/dev/null
name="dav-fixture-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
cid=
cleanup() { if [[ -n "$cid" ]]; then docker rm -f -v "$cid" >/dev/null; fi; }
trap cleanup EXIT
cid=$(docker run -d --pull never --name "$name" --network none --memory 512m --cpus 1 --pids-limit 128 --security-opt no-new-privileges --env POSTGRES_HOST_AUTH_METHOD=trust --env POSTGRES_DB=dav_fixture "$image" -c listen_addresses='')
ready() { for _ in {1..60}; do if docker exec "$cid" sh -c 'test "$(cat /proc/1/comm)" = postgres' && docker exec "$cid" psql -X -U postgres -d dav_fixture -Atqc 'SELECT 1' >/dev/null 2>&1; then return; fi; sleep 1; done; return 1; }
sql() { docker exec -i "$cid" psql -X -v ON_ERROR_STOP=1 -U postgres -d dav_fixture < "$1"; }
ready
sql schema.sql
sql contract.sql
docker kill --signal KILL "$cid" >/dev/null
docker start "$cid" >/dev/null
ready
sql restart.sql
python3 -B concurrency.py "$cid"
echo 'Isolated PostgreSQL fixture passed'
