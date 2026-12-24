# DAV server container

**Status, December 23, 2026: development only.** The image builds, starts and passes its own checks on one computer. It is not published, deployed or approved for real data.

It holds the storage engine only: Radicale 3.9.4 without its web client, and vobject 0.9.12. The restore, history and family permission code of DAV is not in it yet.

| File | Purpose |
| --- | --- |
| [Dockerfile](Dockerfile) | Builds on a Python 3.12 Alpine image that you name by digest |
| [runtime-wheel-manifest.json](runtime-wheel-manifest.json), [requirements-runtime.txt](requirements-runtime.txt) | The eight exact wheels and their checksums |
| [radicale.conf](radicale.conf) | Lets nobody in and listens on loopback only, until a real setup replaces it |
| [check-image.sh](check-image.sh) | Builds, checks and scans in one step |
| [runtime-smoke.py](runtime-smoke.py) | The checks that run inside the container |

```bash
deploy/container/check-image.sh <wheel-folder> \
  docker.io/library/python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc \
  goreecloud-dav-development:3.9.4-local <new-output-folder>
```

It stops with an error on a wrong wheel, a failed check, a critical or high finding, a secret, or a scan that saw too few packages. It publishes nothing and opens no port. Building the Radicale wheel is described in [imports/radicale](../../imports/radicale/README.md).

## What was checked

- **Isolation:** no network, read-only root, not root, no extra rights, 256 MB of memory and a temporary storage folder.
- **Default setup:** nobody can sign in.
- **Two made-up people:** each reaches only their own calendar. A save based on an old version is refused. The calendar is unchanged after a restart of the server.
- **Trivy 0.77.0:** no known finding in 35 system packages and 8 Python packages, and no secrets. The December 15 image on Debian had 2 critical and 86 high.
- **Why so few:** Alpine has fewer parts, `apk upgrade` takes fixes newer than the base image, and `pip` and `apk` are removed at the end.

## Limits

- Python itself is compiled into the base image, and Trivy does not list it. Compare its version with python.org's security releases by hand. It is 3.12.16, the newest 3.12 release on December 23, 2026.
- `apk upgrade` takes what is current on the build day, so two builds on different days can differ.
- A clean scan is true for one day. Scan again before any use.
- The built-in Radicale server is meant for testing. A production server, sign-in, TLS, storage, backup and a health check are still to be chosen.
- Not tried: GoreeCloud Containers, Podman, ARM computers, a real calendar app, a crash or a full disk.
