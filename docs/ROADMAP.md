# Roadmap

| Step | State |
| --- | --- |
| 1. Safe building blocks: history, restore, permissions, export | In progress. Restore works for up to 10,000 items in one step, also when the power fails. The server keeps the old version of every change. The administrator can go back to any of them with a command. Applying decisions about conflicts is open |
| 2. Server: real sign-in, management API, production web server, backup | In progress. Device passwords, permission checks for every request, and their management after a sign-in work; and the server answers an independent calendar app. A copy of the whole server can be restored. The sign-in works with the engine of GoreeCloud Identity in a test setup, and HTTPS in front works on one computer. Registering at the live Identity and the management API are open |
| 3. DAV Admin and command line | Not started |
| 4. DAV Connect for Android | In progress. Signing in, syncing by itself, the approved screens and two widgets work on an emulator, and the app runs on one real phone with made-up data. A restart and a day of normal use there are next |
| 5. Tests with real calendar apps, phones, crashes and restores from backup | Not started |
| 6. First release | Not started |
| 7. Moving real calendars and contacts | Needs separate approval |

A release needs a vulnerability check of the exact version, a tested restore from backup, accessibility checks, and working connections to the [platform systems](INTEGRATIONS.md) that apply.

---
Internal document revision: rev.15. Last edited: 2026-12-25T11:40:20Z.
