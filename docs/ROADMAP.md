# Roadmap

| Step | State |
| --- | --- |
| 1. Safe building blocks: history, restore, permissions, export | In progress. Restore works for up to 10,000 items in one step, also when the power fails. The server keeps the old version of every change. The administrator can go back to any of them with a command. Applying decisions about conflicts is open |
| 2. Server: real sign-in, management API, production web server, backup | In progress. Device passwords, permission checks for every request, and their management after a sign-in work; and the server answers an independent calendar app. A copy of the whole server can be restored. The sign-in works with the engine of GoreeCloud Identity in a test setup, and HTTPS in front works on one computer. The management API works and is tested. DAV Admin is registered at the live Identity since December 27, 2026; nobody has signed in there yet |
| 3. DAV Admin and command line | In progress. DAV Admin works in a real browser with a made-up family. The server can let new people in, but the page for it is missing, and there is no setup and no safety copies. The first sign-in at the live Identity is next |
| 4. DAV Connect for Android | In progress. Signing in, syncing by itself, the approved screens and two widgets work on an emulator, and the app runs on one real phone with made-up data. It went through a restart and a day of observation there. A day of normal use is next |
| 5. Tests with real calendar apps, phones, crashes and restores from backup | Not started |
| 6. First release | Not started |
| 7. Moving real calendars and contacts | Needs separate approval |

A release needs a vulnerability check of the exact version, a tested restore from backup, accessibility checks, and working connections to the [platform systems](INTEGRATIONS.md) that apply.

---
Internal document revision: rev.19. Last edited: 2027-01-02T00:00:00Z.
