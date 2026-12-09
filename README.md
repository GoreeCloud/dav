# GoreeCloud DAV

Revision: 1 · Last edited: 2026-12-09T18:29Z

**Your information. Connected. Synchronized. Yours.**

Development-stage native open-source Rust personal information backend. I will develop a self-hosted CalDAV, CardDAV and WebDAV service for calendars, contacts, scheduling, synchronization, scoped sharing and task interoperability, with a premium web control center, CLI and native APIs.

The Rust workspace includes experimental in-memory, native SQLite and native PostgreSQL resource adapters. Synthetic checks cover SQLite persistence and process-exit recovery, and selected parity cases across memory, SQLite and a disposable PostgreSQL fixture. These are storage-level checks only: no network server, DAV protocol conformance, authenticated access, production database, client compatibility, deployment or release is qualified. Workspace CI uses Rust 1.99.1. Existing authorities remain unchanged until separately qualified and approved.

## Documentation

- [Roadmap](docs/ROADMAP.md)
- [Features](docs/FEATURES.md)
- [Objectives](docs/OBJECTIVES.md)
- [Resource core](docs/RESOURCE-CORE.md)
- [SQLite storage](docs/SQLITE-STORAGE.md)
- [PostgreSQL synthetic fixture](storage/postgres/README.md)
- [Native PostgreSQL adapter](docs/POSTGRES-ADAPTER.md)

## License

Original GoreeCloud DAV source is licensed under the GNU Affero General Public License, version 3 or (at your option) any later version (AGPL-3.0-or-later). See [LICENSE](LICENSE). This license statement covers original GoreeCloud DAV source; third-party dependencies retain their own licenses and notices.
