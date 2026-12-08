# GoreeCloud DAV

**Your information. Connected. Synchronized. Yours.**

Planning-stage native open-source Rust personal information server. I will develop a self-hosted CalDAV, CardDAV and WebDAV service for calendars, contacts, scheduling, synchronization, scoped sharing and task interoperability, with a premium web control center, CLI and native APIs.

An experimental Rust resource core and native SQLite adapter are available for synthetic tests. SQLite persistence, guarded writes, rollback and process-exit recovery are tested; no network server, DAV protocol conformance, authenticated access, production database, client compatibility, deployment or release. Workspace CI uses Rust 1.99.1. Existing authorities remain unchanged until separately qualified and approved.

## Documentation

- [Roadmap](docs/ROADMAP.md)
- [Features](docs/FEATURES.md)
- [Objectives](docs/OBJECTIVES.md)
- [Resource core](docs/RESOURCE-CORE.md)
- [SQLite storage](docs/SQLITE-STORAGE.md)
- [PostgreSQL synthetic fixture](storage/postgres/README.md)
- [Native PostgreSQL adapter](docs/POSTGRES-ADAPTER.md)

## License

Original GoreeCloud DAV source is licensed under the GNU Affero General Public License, version 3 or (at your option) any later version (AGPL-3.0-or-later). See [LICENSE](LICENSE). No upstream code is included in this documentation baseline.
