# GoreeCloud DAV — Implemented-Features

| Document control | Value |
|---|---|
| Authority | GoreeCloud founder |
| Date | 2026-12-07 |
| Status | Planning; implementation unverified |

Development baseline 0.1.0-dev.1: original in-memory resource model, conditional mutations, stable UID, scoped change cursors and quotas. Nine local synthetic tests, formatting and Clippy passed. No HTTP server, protocol implementation, authentication, UI, integrations, deployment or release. Development candidate 0.1.0-dev.2 adds a native SQLite adapter for trusted synthetic databases, transactional revisions/journal, persisted history and recovery. Nine additional storage tests passed locally, including abrupt process termination. No production storage qualification. See [resource core](RESOURCE-CORE.md) for limitations.

## Planned scope
I will implement calendars (VEVENT, recurrence/exceptions, timezones, all-day, invitations, RSVP, subscriptions, availability, reminders, birthdays/holidays, booking); contacts (multiple books, photos, groups, organizations, relationships, custom fields, favorites, dedup/merge, directories, import/export); VTODO interoperability (subtasks, priority, recurrence, due dates, progress, relationships and shared lists without replacing Vikunja); VJOURNAL; family/team/organization sharing, delegated access and revocation; sync tokens, ETags, tombstones, conflicts and push hints.

Signature: Unified Personal Graph, Sync Intelligence, DAV Inspector, Universal Discovery, Smart Merge, Availability Engine, Family Hub, Collection Federation, Migration Studio, Access Inspector, Compatibility Engine, Live Event Bus, Virtual Collections, Smart Collections, Data Health Center, Connection Profiles, Automation Engine, opt-in AI-assisted organization. General files and rich notes remain with owning services.

## 0.1.0-dev.3 candidate

PostgreSQL synthetic SQL storage fixture: scoped keys, bounded resource and journal mutation contract, transactional rollback, actual restart and competing-write checks. No native driver, production database or full parity claim. See [fixture](../storage/postgres/README.md).

## 0.1.0-dev.4 candidate

Native synchronous PostgreSQL adapter via pinned Rust postgres 0.19.15. Scope-bound in-process cursors, repeatable-read snapshot/delta and transactional mutations; selected three-backend parity scenarios passed. Unix-socket synthetic fixture only, not full production parity or deployment. See [adapter](POSTGRES-ADAPTER.md).
