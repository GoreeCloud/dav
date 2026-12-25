# DAV Connect

<img src="https://raw.githubusercontent.com/GoreeCloud/brand-assets/main/products/dav-connect/app-icon.svg" width="96" alt="GoreeCloud DAV Connect icon: a calendar page and a contact card inside a ring of two arrows">

DAV Connect will keep the calendar and contacts of an Android phone in sync with a family's own DAV server.

**There is no app to install yet.** So far this folder builds and tests the part that it reuses from DAVx5. The sync engine and the screens come next.

## Build and test

You need Java 21 and the Android SDK.

```bash
imports/davx5/prepare.sh
cd apps/connect
./gradlew :synctools:testDebugUnitTest
```

Every library is checked against the checksums in `gradle/verification-metadata.xml`. An unknown or changed one stops the build.

The checksums leave out six old libraries with known vulnerabilities, or with a sibling that has one. They belong to Android's code checker, which does not run yet. Raise their versions before it does.

## License

GPL-3.0-only, because the reused part has that license. See [imports/davx5](../../imports/davx5/README.md). The text is in [LICENSE](../../LICENSE).

---
Internal document revision: rev.1. Last edited: 2026-12-25T02:06:40Z.
