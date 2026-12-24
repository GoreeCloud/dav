# Implemented features

Everything below is a tested building block that works on made-up data. None of it runs as a service, and none has real sign-in. Python 3.12 on 64-bit Linux only.

| Feature | What it does | Main limits |
| --- | --- | --- |
| Storage engine | Radicale 3.9.4 without web pages. Events, tasks and contacts can be created, read, changed and deleted, and survive a restart | Not tried with a real calendar app or phone |
| Encrypted history | Keeps earlier versions, encrypted with AES-256-GCM | Names and versions are not encrypted. No key management |
| Restore an earlier version | Puts one item back. Needs two permissions, keeps the replaced version for undo, and is refused if another device saved first | One item at a time, or as part of a collection |
| Bring back a deleted item | Creates it again, only after the server says it is gone. Never replaces an item, and never makes a second copy of one that was moved | One item at a time, or as part of a collection |
| Restore a whole collection | Shows every change first, then restores one item after another. Newer items are kept. It stops at the first problem and says what is done and what is not. The whole restore can be undone, and later edits are kept | At most 64 items and 8 MiB. Other devices can see it half done while it runs |
| Restore notes | Each restore is noted before it writes. After a crash, or when the item cannot be read, the note stays open and blocks another restore of that item until it is settled | Tested by killing the process midway, not by cutting power |
| Write fence | Stands in front of the storage engine. A restore's write passes once, unchanged, and only while its note is open. A closed note is therefore final, also when the connection was lost and the write is still on its way. A note cannot be closed while the server is still writing | Client and server must use the same journal file on one computer |
| Mass-deletion guard | Stops a sync preview that would delete more than allowed | Preview only |
| Conflict records | Keeps every version when two devices change the same item. A person's decision is recorded | Decisions are not applied yet |
| Family permissions | Per person, device and action, with an end date. Withdrawing one works even when storage is full | The caller says who is asking; nothing checks it yet |
| Export | Writes a collection to a checkable ZIP file | Not encrypted. No import |
| Diagnostics | Counts and states without names or contents | Reads test files only |
| Development container | Runs the engine without root and lets nobody in by default | Holds the engine only. Not published |

**How it is tested.** 208 tests cover our own rules, and 118 use the real engine. A separate check removes 37 restore safeguards one at a time and makes sure that a test notices each one. It all runs on every change. The reviews are by the author, not independent.

**Known gaps in restore.** A permission withdrawn in the instant between the last check and the write does not stop that one write. Late writes were tested with a paused, a repeated and a killed request inside the test setup, not yet over a real network.

---
Internal document revision: rev.4. Last edited: 2026-12-24T14:23:43Z.
