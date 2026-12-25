# DAV Connect

<img src="https://raw.githubusercontent.com/GoreeCloud/brand-assets/main/products/dav-connect/app-icon.svg" width="96" alt="GoreeCloud DAV Connect icon: a calendar page and a contact card inside a ring of two arrows">

DAV Connect will keep the calendar and contacts of an Android phone in sync with a family's own DAV server.

**There is no app to install yet.** Signing in and syncing work, also in the background. The screens come next.

| Folder | Contents |
| --- | --- |
| `engine` | The sync engine: our own code |
| `synctools`, `davx5` | What it reuses from DAVx5. Not stored here, see below |

## How it syncs

1. It sends what changed on the phone. Every change names the version it was made from, and the server refuses it when there is another one by then.
2. Then both versions are kept, and the calendar shows the server's. The person decides: this one, the other one, or both as two events.
3. It asks the server what changed since last time, and gets only that. An item that is being edited right now is left alone until the next sync.

A break at any point loses nothing: the next sync goes on from there. When only the server's answer got lost, the engine recognizes its own upload.

## Signing in

1. The app asks the person's own server where people sign in (`/.well-known/oauth-protected-resource`). That document must be about exactly this server.
2. The person signs in there with the phone's own browser. The app uses OpenID Connect with an authorization code and PKCE, and checks the signed answer.
3. With this sign-in it gets a password for this phone from the server, and then gives the sign-in back. It never sees the person's own password.

The password is kept encrypted, with a key that stays in Android's key store. This part is based on GoreeCloud Notify.

## In the background

Android starts a sync every hour, and a few seconds after the person changes something. All calendars are in one Android account. Every address book has one of its own, because Android cannot tell them apart otherwise.

Turning something off, or signing out, first sends what the server does not have yet. When that fails, nothing is removed, unless the person says that it may be lost.

The app that uses this engine must switch off Android's backup (`allowBackup`), because conflicts keep the text of events.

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
Internal document revision: rev.3. Last edited: 2026-12-25T20:16:54Z.
