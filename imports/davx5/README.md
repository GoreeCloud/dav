# Reused part of DAVx5

DAV Connect, the Android app of DAV, turns events, tasks and contacts into what Android stores, and back. For that it reuses `synctools` from [DAVx5](https://github.com/bitfireAT/davx5-ose) by its contributors. The source is not stored here. The script gets it from upstream at one exact commit and adds our changes.

| File | Purpose |
| --- | --- |
| [upstream.txt](upstream.txt) | The exact version and commit |
| [synctools.patch](synctools.patch) | Our whole change to its source |
| [synctools.build.gradle.kts](synctools.build.gradle.kts) | Its build file, made to stand alone. It also raises three libraries that have known vulnerabilities |
| [prepare.sh](prepare.sh) | Gets the source and puts it into `apps/connect/synctools` |

## What we change

- **Time zones:** an event that names its zone like `/freeassociation.sourceforge.net/Tzfile/Europe/Vienna`, as some mail programs do, stopped with an error, because the found zone was not used. A blank name matched any zone. `Z` and offsets such as `+02:00` stay what they are. Four tests show it.
- **Credit:** two files come from OpenTasks by dmfs GmbH, under Apache-2.0. Their copyright notice, the license and the notice file are back.

## License and name

DAVx5 is under GPL version 3, without "or any later version". So DAV Connect as a whole is under **GPL-3.0-only**. DAV Connect is not DAVx5 and is not made or supported by its authors. Their name, logo, texts and screens are not used.

## Moving to a newer version

1. Read what changed upstream.
2. Change `upstream.txt`. The patch must apply without fuzz. Drop a change when upstream has it.
3. Compare the versions in `apps/connect/gradle/libs.versions.toml` with upstream, and write the checksums again.
4. Run all tests of `synctools`.

---
Internal document revision: rev.1. Last edited: 2026-12-25T02:06:40Z.
