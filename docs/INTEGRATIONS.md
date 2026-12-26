# Integrations

## GoreeCloud platform systems

None is connected in real use yet. All six must work, or have a written reason why they do not apply, before DAV can reach the Anchor stage.

| System | Planned role | State |
| --- | --- | --- |
| GoreeCloud UI | Look, layout and accessibility of DAV Admin and Connect | In DAV Connect: colors, motion, the floating bar, frosted glass, and the settings for screenshots and AI. Missing in DAV Admin, which does not exist yet |
| Mesh | Lets other GoreeCloud apps use DAV through set permissions | Missing |
| Identity | Says who is signed in. DAV will not make its own accounts | In development. DAV checks its sign-ins by its rules for services, and DAV Connect signs people in with it. Both are tested with a made-up one. The permission `dav.devices.manage` was approved on December 24, 2026. DAV Admin needs one more, `dav.admin`, which is not approved yet |
| Open Sync | App settings only. DAV itself stays in charge of calendars and contacts | Missing |
| Wardveil | Receives security events, without personal contents | Missing |
| GoreeShield | Consent and privacy choices | Missing |

## Other software

| Software | Role | State |
| --- | --- | --- |
| Radicale 3.9.4 | Storage engine | Used in tests and in the development container |
| CalDAV and CardDAV apps | Any app that follows the standards | vdirsyncer 0.21.0 works in tests. No phone was tried |
| GoreeCloud Contacts | Will use DAV through its standard interface | Not started |

---
Internal document revision: rev.6. Last edited: 2026-12-26T23:45:22Z.
