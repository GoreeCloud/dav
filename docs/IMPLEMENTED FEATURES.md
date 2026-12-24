# Implemented features

Everything below is tested on made-up data only. DAV can run as a server, but it is not installed anywhere, and signing in with GoreeCloud Identity is tested only with a made-up one. Python 3.12 on 64-bit Linux only.

| Feature | What it does | Main limits |
| --- | --- | --- |
| Storage engine | Radicale 3.9.4 without web pages. Events, tasks and contacts can be created, read, changed and deleted, and survive a restart | Tried with vdirsyncer, not with a phone |
| Server | One program that answers calendar apps. It listens only on its own computer; another web server brings HTTPS. It bounds slow, large and many requests, and writes no names into its log. Only one server can use a data folder | One computer, one process |
| Copy of the server | Made while the server runs. Changes wait only for a moment, so calendars and history fit together. A check finds missing, changed and added files and a wrong key. Restoring needs an empty folder and never replaces anything | The copy is not encrypted: give it to a backup program that encrypts, such as Kopia, and delete it. The key of the history is not in it and must be kept apart. A device that was withdrawn after the copy works again, so the tool lists all devices after a restore |
| Administrator's tool | Prepares the server, makes calendars and address books, gives and withdraws permissions and device passwords, and links and removes people. Answers are JSON | Runs on the server itself. No page for it |
| Encrypted history | Before the server changes, moves or deletes an item, the old version is on the disk, encrypted with AES-256-GCM. When that is not possible, the change is refused. Old versions end after 365 days, or as many as the settings say | At most 512 MiB. When that is full, versions older than 30 days end sooner. If all are newer, changes are refused until there is room. Names, times and versions are not encrypted. No key management. Bringing back a version still needs a script |
| Restore an earlier version | Puts one item back. Needs two permissions, keeps the replaced version for undo, and is refused if another device saved first | One item at a time, or as part of a collection |
| Bring back a deleted item | Creates it again, only after the server says it is gone. Never replaces an item, and never makes a second copy of one that was moved | One item at a time, or as part of a collection |
| Restore a whole collection | Shows every change first, then makes all of them in one step or none. It happens only if nothing changed since the preview. Newer items are kept, and moved events are not copied. The whole restore can be undone, and later edits are kept | At most 10,000 items and 64 MiB. If any item is edited in between, a new preview is needed |
| Restore notes | Each restore is noted before it writes. After a crash, or when the item cannot be read, the note stays open and blocks another restore of that item until it is settled | Power cuts are tested on a rebuilt disk image, not by pulling a plug |
| Write fence | Stands in front of the storage engine. A restore's write passes once, unchanged, and only while its note is open. A closed note is therefore final, also when the connection was lost and the write is still on its way. A note cannot be closed while the server is still writing | Client and server must use the same journal file on one computer |
| Mass-deletion guard | Stops a sync preview that would delete more than allowed | Preview only |
| Conflict records | Keeps every version when two devices change the same item. A person's decision is recorded | Decisions are not applied yet |
| Family permissions | Given to a person for each calendar, with an end date. A device never has more than its person, and can be given less. Withdrawing works even when storage is full. The engine checks for every request: a device sees only the calendars that it may read, and deleting or moving an item needs its own permission | A whole calendar can only be made by an administrator. Calendars of someone else are reached by their address, not listed |
| Device passwords | Calendar apps can only send a name and a password. Each device gets a random one of its own, shown once and stored only as a checksum. It either only reads or does everything that its person may do. It ends on its date and can be withdrawn alone | At most 20 devices for each person and 366 days |
| Managing one's devices | Over HTTP and JSON, after a sign-in with GoreeCloud Identity that Identity confirms each time. Creating one needs a sign-in within five minutes, withdrawing does not. A person must first be linked to an account by an administrator. Calendars keep working while Identity is down | No page or app uses it yet. A device password still works after the person's account at Identity was disabled, until an administrator removes the person in DAV |
| Export | Writes a collection to a checkable ZIP file | Not encrypted. No import |
| Diagnostics | Counts and states without names or contents | Reads test files only |
| Development container | Runs the whole server without root, with a read-only system and no network. Without settings it does not start. It is checked from the inside and scanned | Not published. HTTPS in front was tested on one computer, not with a phone |

**How it is tested.** 237 tests cover our own rules, and 202 use the real engine. A separate check removes 108 safeguards of restore, access, sign-in, server, copy and history one at a time and makes sure that a test notices each one. It all runs on every change.

**A real calendar app.** vdirsyncer, an independent program, gets an address, a name and a device password. It finds the calendar and the address book by itself and syncs two devices with the running server. New items, changes and deletions arrive, two changes to one item are noticed and neither is lost, a reading device changes nothing, and a withdrawn one gets nothing new.

**Power cuts.** A test records every write to a small ext4 disk during three restores. It then rebuilds the disk as after a power cut, at about 300 moments, also with writes that were lost or only partly done. Each time DAV must start, show the collection as it was or as it became, and settle the open note correctly. The first full run, on December 24, 2026, found no problem in 318 cuts. The same test without disk flushes must fail, and it does: 46 and 168 problems. It does not cover other file systems, or a disk that says that data is stored when it is not.

The reviews are by the author, not independent.

**How fast it is.** Measured on December 24, 2026 on a busy laptop, with a made-up calendar of 10,000 events, without sign-in checks and without a network. Restoring 20 changed events took 22 seconds. Restoring all 10,000 took 74 seconds when they were changed and 77 seconds when they were deleted. Other devices had to wait 2.5 and 2.4 seconds of that. It needed up to 166 MiB of memory for client and server together. `tests/backend/measure_large_collection.py` repeats the measurement.

**Known gaps in restore.** The one-step restore uses internals of Radicale 3.9.4, so every engine update needs its tests again. It needs Linux and a file system that can exchange folders; elsewhere it refuses and changes nothing. A permission withdrawn in the instant between the last check and the write does not stop that one write. Late writes were tested with a paused, a repeated and a killed request inside the test setup, not yet over a real network.

---
Internal document revision: rev.14. Last edited: 2026-12-24T23:13:12Z.
