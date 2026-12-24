# Planned features

None of this exists yet. The order can change.

| Feature | Accepted when |
| --- | --- |
| Every change is kept | Before the server changes or deletes an item, the old version is in the encrypted history, also after a crash. When it cannot be saved, the change is refused. Old versions end after a set time |
| Registration at GoreeCloud Identity | DAV is registered at the live Identity. The sign-in already passes its tests with the engine of Identity in a test setup |
| Management API and command line | Everything a person can do in the interface also works from scripts |
| Settings for AI | A place to connect a GoreeCloud AI server or an OpenRouter key, off by default. DAV has no AI feature, and says so there |
| DAV Admin | A web interface for collections, devices, permissions, history and backups, usable by keyboard and screen reader |
| DAV Connect for Android | Contacts, calendars and tasks sync both ways, also after being offline. It will build on DAVx5's open source engine, whose rights review is not finished |
| Device setup | A code that works once and expires |
| Sharing between servers | Only with servers that both sides allowed, without loops |
| vCard 4.0 | A released vobject and Radicale support it |

Existing Radicale servers stay in charge of real data until a move is tested and approved separately.

---
Internal document revision: rev.10. Last edited: 2026-12-24T20:24:50Z.
