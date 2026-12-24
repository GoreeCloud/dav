# Implemented features

Everything below is a tested building block that works on made-up data. None of it runs as a service, and none has real sign-in. Python 3.12 on 64-bit Linux only.

| Feature | What it does | Main limits |
| --- | --- | --- |
| Storage engine | Radicale 3.9.4 without web pages. Events, tasks and contacts can be created, read, changed and deleted, and survive a restart | Not tried with a real calendar app or phone |
| Encrypted history | Keeps earlier versions, encrypted with AES-256-GCM | Names and versions are not encrypted. No key management |
| Restore an earlier version | Puts one item back. Needs two permissions, keeps the replaced version for undo, and is refused if another device saved first | One item at a time |
| Bring back a deleted item | Creates it again, only after the server says it is gone. Never replaces an item, and never makes a second copy of one that was moved | One item at a time |
| Mass-deletion guard | Stops a sync preview that would delete more than allowed | Preview only |
| Conflict records | Keeps every version when two devices change the same item. A person's decision is recorded | Decisions are not applied yet |
| Family permissions | Per person, device and action, with an end date. Withdrawing one works even when storage is full | The caller says who is asking; nothing checks it yet |
| Export | Writes a collection to a checkable ZIP file | Not encrypted. No import |
| Diagnostics | Counts and states without names or contents | Reads test files only |
| Development container | Runs the engine without root and lets nobody in by default | Holds the engine only. Not published |

**How it is tested.** 208 tests cover our own rules, and 68 use the real engine. A separate check removes 11 restore safeguards one at a time and makes sure that a test notices each one. It all runs on every change. The reviews are by the author, not independent.

**Known gaps in restore.** A permission withdrawn in the instant between the last check and the write does not stop that one write. An attempt is not recorded before the write, so after a crash nothing says which item to check.

---
Internal document revision: rev.1. Last edited: 2026-12-23T22:07:25Z.
