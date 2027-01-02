# Radicale engine

DAV Server stores calendars, contacts and tasks with [Radicale](https://github.com/Kozea/Radicale), under GPL-3.0-or-later. DAV uses its server part only. The web client is left out, because DAV gets its own interface.

| File | Purpose |
| --- | --- |
| [upstream.txt](upstream.txt) | The exact version and commit |
| [backend-only.patch](backend-only.patch) | Our whole change to it: no web client, none by default, and HTTP 413 for the engine's resource-size overflow (not a failed precondition) |
| [prepare.sh](prepare.sh) | Builds the wheel from an upstream checkout, without network access |

```bash
imports/radicale/prepare.sh <radicale-checkout> <new-output-folder> <python-with-setuptools-and-wheel>
```

With setuptools 84.2.1 and wheel 0.48.0, version 3.9.4 gives `radicale-3.9.4-py3-none-any.whl` with SHA-256 `3debf6827c12aa06fdcb2de6380d6a181dd49c1780d9073f0220768cd118ef0b`. Two separate builds were identical.

## Moving to a newer version

1. Read the upstream changelog, not only advisory databases. Version 3.9.4 fixed three problems that `tests/backend/test_engine_safety.py` shows in 3.9.3, and OSV had listed none.
2. Change `upstream.txt`. The patch must apply without fuzz.
3. Build twice and compare. Then run the upstream tests, `tests/backend` and `tests`.
4. Update the version and checksum in `requirements` and `deploy/container`.

## vobject

Use a released vobject below 1.0.0, as Radicale 3.9.4 requires. An unreleased 1.0.0 was tried on December 14 for vCard 4.0 and is no longer used, so our date fix in `report.py` is not needed either. vCard 4.0 waits for upstream.
