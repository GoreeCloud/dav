# Integrations

## GoreeCloud platform systems

None is connected in real use yet. All six must work, or have a written reason why they do not apply, before DAV can reach the Anchor stage.

| System | Planned role | State |
| --- | --- | --- |
| GoreeCloud UI | Look, layout and accessibility of DAV Admin and Connect | In DAV Connect: colors, motion, the floating bar, frosted glass, and the settings for screenshots and AI. In DAV Admin: the look, the side panel, the floating bar, light and dark, and the same settings, written for the web without a copy of GoreeCloud UI |
| Mesh | Lets other GoreeCloud apps use DAV through set permissions | Missing |
| Identity | Says who is signed in. DAV will not make its own accounts | In development. DAV checks its sign-ins by its rules for services, and DAV Connect signs people in with it. Both are tested with a made-up one. The permission `dav.devices.manage` was approved on December 24, 2026. DAV Admin signs people in too, with a key of its own and the permission `dav.server.manage`, which was approved on December 26, 2026 and is registered since December 27. When somebody without an account in DAV signs in, DAV keeps the username that Identity gives with every check, until that person is let in or thirty days have passed. It needs no further permission for that |
| Open Sync | App settings only. DAV itself stays in charge of calendars and contacts | Missing |
| Wardveil | Receives security events, without personal contents | Missing |
| GoreeShield | Consent and privacy choices | Missing |

## Other software

| Software | Role | State |
| --- | --- | --- |
| Radicale 3.9.4 | Storage engine | Used in tests and in the development container |
| CalDAV and CardDAV apps | Any app that follows the standards | vdirsyncer 0.21.0 works in tests. No phone was tried |
| GoreeCloud Contacts | Will use DAV through its standard interface | Not started |

## Shared contract qualification increment

The device-access test suite now exercises same-UID resources in separate accounts, conditional retry/stale-write rejection followed by grant revocation, and recurring VTODO extension preservation across a read/edit/write. These are synthetic installed-backend tests, not evidence of production Mesh or consumer integration.

---
Internal document revision: rev.11. Last edited: 2027-01-01T23:43:43Z.
