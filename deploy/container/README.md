# DAV server container

**Status, December 24, 2026: development only.** The image builds, starts and passes its own checks. It is not published, deployed or approved for real data.

It holds the whole DAV server: the storage engine without its web pages, history, restore, permissions, device passwords and the administrator's tool.

| File | Purpose |
| --- | --- |
| [Dockerfile](Dockerfile) | Builds on a Python 3.12 Alpine image that you name by digest |
| [requirements-runtime.txt](requirements-runtime.txt) | The thirteen exact libraries and their checksums |
| [check-image.sh](check-image.sh) | Builds, checks and scans in one step |
| [runtime-smoke.py](runtime-smoke.py) | The checks that run inside the container |
| [Caddyfile](Caddyfile) | Settings for the Caddy web server in front, which brings HTTPS |

```bash
ci/setup.sh <new-folder>
deploy/container/check-image.sh <new-folder>/container-wheels \
  docker.io/library/python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc \
  goreecloud-dav-development:local <new-output-folder>
```

`tests/client/https_in_front.py` then starts the image together with Caddy 2.11.9 and syncs two devices over HTTPS.

The build stops with an error on a wrong library, a failed check, a critical or high finding, a secret, or a scan that saw too few packages. It publishes nothing and opens no port.

## What it needs from outside

| Folder | Holds | Rights |
| --- | --- | --- |
| `/etc/goreecloud-dav` | `dav.toml`, the key of the history, DAV's key for Identity and, for the pages of DAV Admin, one more key for Identity. The keys must belong to user 10001 and be readable only by it | Read-only, except while the administrator's tool prepares the server |
| `/var/lib/goreecloud-dav` | The data folder | Writable. It must be on a disk of this computer, not on network storage |
| `/run/goreecloud-dav` | The socket file for the web server in front, which brings HTTPS | Writable, shared with that web server, which must run as user or group 10001 |

The container needs no network, except for asking GoreeCloud Identity when people manage their devices. The root can be read-only. The administrator's tool runs in the same container: `/opt/dav/bin/python -m services.dav_policy.admin /etc/goreecloud-dav/dav.toml`.

## What is checked

- **Isolation:** no network, read-only root, not root, no extra rights, 256 MB of memory and temporary folders.
- **Default:** without settings it does not start. There are none in the image.
- **Two made-up people:** each reaches only their own calendar. A save based on an old version is refused, and an app cannot delete a calendar.
- **Copy:** a copy is made while it runs, all data is deleted, and everything comes back. A withdrawn device is out at once.
- **HTTPS:** an independent calendar app syncs two devices through Caddy. DAV has no network and cannot change its settings or key. Moving an item works, a client cannot lie about the address, requests over 4 MiB are refused, and no log names a person or calendar.
- **Trivy 0.77.0:** scans the system packages and all thirteen libraries, and looks for secrets.
- **Why so few parts:** Alpine is small, `apk upgrade` takes fixes newer than the base image, and `pip` and `apk` are removed at the end.

## Limits

- Python itself is compiled into the base image, and Trivy does not list it. Compare its version with python.org's security releases by hand. It is 3.12.16, the newest 3.12 release on December 23, 2026.
- `apk upgrade` takes what is current on the build day, so two builds on different days can differ.
- A clean scan is true for one day. Scan again before any use.
- The HTTPS test uses a certificate that Caddy makes itself, on one computer. A public certificate and a phone were not tried.
- There is no health check in the image.
- Not tried: GoreeCloud Containers, Podman, ARM computers, a full disk.
