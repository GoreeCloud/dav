# Reused part of DAVx5

DAV Connect, the Android app of DAV, reuses two parts of [DAVx5](https://github.com/bitfireAT/davx5-ose) by its contributors: `synctools`, which turns events, tasks and contacts into what Android stores, and back; and 23 files of its core with their tests, which read and write calendars and address books on Android and on the server. The source is not stored here. The script gets it from upstream at one exact commit and adds our changes.

| File | Purpose |
| --- | --- |
| [upstream.txt](upstream.txt) | The exact version and commit |
| [synctools.patch](synctools.patch) | Our whole change to `synctools` |
| [engine.files](engine.files) | The files of the core that we take |
| [engine.patch](engine.patch) | Our whole change to them |
| [synctools.build.gradle.kts](synctools.build.gradle.kts) | Its build file, made to stand alone. It also raises three libraries that have known vulnerabilities |
| [prepare.sh](prepare.sh) | Gets the source and puts it into `apps/connect/synctools` and `apps/connect/davx5` |

## What we change

- **Time zones:** an event that names its zone like `/freeassociation.sourceforge.net/Tzfile/Europe/Vienna`, as some mail programs do, stopped with an error, because the found zone was not used. A blank name matched any zone. `Z` and offsets such as `+02:00` stay what they are. Four tests show it.
- **Pictures of contacts:** a picture that is only a link is not downloaded, because that would tell a stranger's server about the phone. DAVx5 downloads it, and forgets the link when that fails. Here the link always stays, also after an edit. A test shows it.
- **Core:** the address book gets what it needs directly, instead of from the settings and accounts of DAVx5. A workaround for Android 7 is left out.
- **Credit:** two files come from OpenTasks by dmfs GmbH, under Apache-2.0. Their copyright notice, the license and the notice file are back.

## What we do ourselves

The order of a sync, and what happens when two devices change the same item. In DAVx5 the server's version then replaces the one on the phone. In DAV Connect both are kept until the person decides. This is in [`apps/connect/engine`](../../apps/connect/engine).

## License and name

DAVx5 is under GPL version 3, without "or any later version". So DAV Connect as a whole is under **GPL-3.0-only**. DAV Connect is not DAVx5 and is not made or supported by its authors. Their name, logo, texts and screens are not used.

## Moving to a newer version

1. Read what changed upstream.
2. Change `upstream.txt`. The patch must apply without fuzz. Drop a change when upstream has it.
3. Compare the versions in `apps/connect/gradle/libs.versions.toml` with upstream, and write the checksums again.
4. Run all tests, also those on an emulator.

---
Internal document revision: rev.2. Last edited: 2026-12-25T11:40:20Z.
