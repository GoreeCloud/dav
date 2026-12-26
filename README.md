# GoreeCloud DAV

**Your information. Everywhere. Under your control.**

<img src="https://raw.githubusercontent.com/GoreeCloud/brand-assets/main/products/dav/app-icon.svg" width="96" alt="GoreeCloud DAV icon: a calendar page and a contact card on one ring">

DAV will keep a family's calendars, contacts and tasks on its own server, and in step on every device. It uses the open CalDAV and CardDAV standards, so other calendar and contact apps can work with it too.

**Do not use it for real data yet.** This is an early development source. There is no release, no app of its own, and the sign-in with a GoreeCloud account is tested only with a made-up one. Everything here runs on made-up data inside tests.

## What works today

- **Storage engine:** [Radicale](https://github.com/Kozea/Radicale) 3.9.4 without its web pages, built from source and checked against a recorded checksum. See [imports/radicale](imports/radicale/README.md).
- **Encrypted history:** earlier versions of an item are kept, encrypted.
- **Careful restore:** one item, or a whole calendar or address book of up to 10,000 items, can go back to an earlier version. Deleted items come back too, and a restore can be undone. A whole restore happens in one step or not at all. An edit from another device is never overwritten, and after a crash DAV knows what to check.
- **A server for calendar apps.** An independent app, vdirsyncer, syncs two devices with it in every test run.
- **Protection against mass deletion,** conflict records, and a portable export.
- **Family permissions per device:** every request is checked, and each device has a password of its own. A person creates and withdraws it after signing in with GoreeCloud Identity.
- **A development container** with the whole server. Without settings it does not start. See [deploy/container](deploy/container/README.md).

These are building blocks. They are not connected into a running service. The exact state and limits are in [IMPLEMENTED FEATURES](docs/IMPLEMENTED%20FEATURES.md).

## Try the tests

You need 64-bit Linux, Python 3.12 and git. The setup downloads the libraries and builds the engine in one folder.

```bash
ci/setup.sh .work
.work/test/bin/python -B -m unittest discover -s tests
.work/test/bin/python -B -m unittest discover -s tests/backend
```

## Folders

| Folder | Contents |
| --- | --- |
| `services/dav_policy` | Our own code: history, restore, device passwords, permissions, export |
| `apps/cli` | Two small commands that read test files |
| `apps/connect` | DAV Connect, the Android app. It works on an emulator and was tried on one real phone. It is not released |
| `imports/radicale` | How the engine is built from upstream |
| `imports/davx5` | What DAV Connect reuses from DAVx5, and our changes |
| `deploy/container` | The development container |
| `tests` | Tests. Those in `tests/backend` use the real engine |
| `docs` | Changes, features, plans and integrations |

## License

[GPL-3.0-or-later](LICENSE). It fits the engine, which has the same license. DAV Connect, in `apps/connect` and `imports/davx5`, is GPL-3.0-only, because it reuses a part of DAVx5. Other parts keep their own licenses, listed in [THIRD-PARTY.md](THIRD-PARTY.md). The icon is GoreeCloud artwork and is not covered by this license.

Found a security problem? See [SECURITY.md](SECURITY.md).

---
Internal document revision: rev.5. Last edited: 2026-12-25T11:40:20Z.
