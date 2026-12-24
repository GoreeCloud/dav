# Changes

There is no release yet.

## December 24, 2026

- A whole calendar or address book can go back to an earlier state. A preview lists every change first, the result says what was done and what was not, and the whole restore can be undone.
- A restore can no longer be overtaken by its own late write. A new part in front of the storage engine, the write fence, lets a noted write through once, and only while its note is open. A server without the fence is refused before anything is noted or written.
- Every restore leaves a lasting, encrypted note before it writes. After a crash the note names the item to check, and no other restore of that item can start until someone settles it. Settling only reads the item.

## December 23, 2026

- **Security:** the engine is Radicale 3.9.4 instead of 3.9.3. Three problems in the older version were confirmed by our own tests: some stored password hashes worked as the password itself, a hidden line break could add an unchecked property, and a repeat rule that never advances was accepted.
- The engine uses the released vobject 0.9.12 instead of an unreleased 1.0.0. Contacts in the newer vCard 4.0 format are not supported for now.
- One item can go back to an earlier version, with an undo.
- One deleted item can come back, only when the server itself says that it is gone.
- The development container is built on Alpine and checked from the inside.
- First public source. Development before this date happened in private.

## December 14 and 15, 2026

- First tools for encrypted history, conflict records, mass-deletion protection, family permissions, export and diagnostics.

---
Internal document revision: rev.4. Last edited: 2026-12-24T14:23:43Z.
