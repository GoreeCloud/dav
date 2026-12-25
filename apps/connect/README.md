# DAV Connect

<img src="https://raw.githubusercontent.com/GoreeCloud/brand-assets/main/products/dav-connect/app-icon.svg" width="96" alt="GoreeCloud DAV Connect icon: a calendar page and a contact card inside a ring of two arrows">

DAV Connect will keep the calendar and contacts of an Android phone in sync with a family's own DAV server.

**There is no app to install yet.** The sync engine works. The screens, signing in and syncing in the background come next.

| Folder | Contents |
| --- | --- |
| `engine` | The sync engine: our own code |
| `synctools`, `davx5` | What it reuses from DAVx5. Not stored here, see below |

## How it syncs

1. It sends what changed on the phone. Every change names the version it was made from, and the server refuses it when there is another one by then.
2. Then both versions are kept, and the calendar shows the server's. The person decides: this one, the other one, or both as two events.
3. It asks the server what changed since last time, and gets only that. An item that is being edited right now is left alone until the next sync.

A break at any point loses nothing: the next sync goes on from there. When only the server's answer got lost, the engine recognizes its own upload.

## Build and test

You need Java 21 and the Android SDK.

```bash
imports/davx5/prepare.sh
cd apps/connect
./gradlew :synctools:testDebugUnitTest
```

The engine is tested with the real DAV server. Prepare it once with `ci/setup.sh <new folder>`, then:

```bash
python3 ../../tests/client/for_connect.py <new folder>/test/bin/python ./gradlew :engine:testDebugUnitTest
```

`tests/client/emulator.sh` runs the tests that need a real Android, and `tests/client/sabotage_connect.py` breaks one safeguard at a time to see whether a test notices.

Every library is checked against the checksums in `gradle/verification-metadata.xml`. An unknown or changed one stops the build.

The checksums leave out six old libraries with known vulnerabilities, or with a sibling that has one. They belong to Android's code checker, which does not run yet. Raise their versions before it does.

## License

GPL-3.0-only, because the reused parts have that license. See [imports/davx5](../../imports/davx5/README.md). The text is in [LICENSE](../../LICENSE).

---
Internal document revision: rev.2. Last edited: 2026-12-25T11:40:20Z.
