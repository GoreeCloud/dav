# GoreeCloud DAV — SQLite storage

Development candidate 0.1.0-dev.2. I extend the bounded resource model with an original native Rust adapter in crates/dav-sqlite. This is not a server or a production migration.

## Storage contract

A trusted caller creates an empty owner-private file exclusively, then initializes schema version 1 and application ID 1195590742 with a positive, externally supplied database epoch. Reopening requires matching schema version, application ID and expected epoch. Database files are not accepted from users. A gateway must enforce private directories, exclusive file creation, database identity, permissions, authenticated scope and recovery epoch management. The adapter does not yet enforce file ownership or safe path handling itself. Epochs must be unique across independent database lifetimes; restoring an older copy requires a qualified epoch rotation and client rebootstrap protocol.

Strict SQLite tables: metadata, collections, resources and changes. Composite keys scope all rows by account/collection; UID uniqueness and foreign keys are enforced. Mutations use parameterized statements and BEGIN IMMEDIATE; resource changes, revision increment, tombstone and bounded journal retention are committed together. No success revision is returned before commit. Snapshot and delta read through one transaction. Conditions prevent stale revision overwrite. Scope and epoch are cursor-bound, retention is 1024 changes per collection. The limits mirror the memory model: 32 collections, 256 resources per collection, 1 MiB per payload and 16 MiB total. Journal, data and metadata survive reopen. Foreign keys on, trusted schema off, FULL synchronous setting and bounded busy timeout; no runtime SQL, extension loading or network APIs exposed. No encrypted storage, production ACLs, serialized cursor format, backup/restore, migration framework or PostgreSQL adapter.

## Dependency and provenance

Pinned rusqlite 0.41.0 and libsqlite3-sys 0.39.1 (bundled SQLite 3.54.1); Rust 1.99.1 qualification, SQLite crate minimum 1.89, core manifest still 1.85. The previous core compiler cannot build this full workspace. Source and license references: https://github.com/rusqlite/rusqlite/tree/v0.41.0, https://sqlite.org/copyright.html, https://rustsec.org/advisories/RUSTSEC-2026-0459. That advisory identifies 0.39.1 as containing the fix for the affected bundled SQLite versions. Local header, crate manifests, MIT license texts, API locations, build flags, dependency tree, lockfile checksums and target-specific license metadata inspected. Native target dependencies declare MIT, Apache-2.0 or Zlib; SQLite public domain. No upstream code manually copied. Cargo fetch was required for missing cached packages; subsequent tests use the locked offline graph. Full advisory scan, distribution notices/SBOM, broader source audit, newer patch review and deployment qualification remain required. SQLite shell recovery is not used. No claim that all security issues are fixed.

## Evidence

Nine existing core tests plus nine SQLite tests pass locally: reopened data and deletions, atomic rollback on injected SQL failure, abrupt child process exit without destructors during an uncommitted transaction, independent connections rejecting stale writes, scope and UID constraints, database identity and epoch guards, persisted history expiry, quota/validation and runtime SQLite version. Tests use unique private temporary synthetic databases and clean them up. This is process exit, not physical power-loss qualification. Formatting and Clippy with warnings denied pass. Hosted workflow pins checkout SHA and Rust toolchain, fetches locked dependencies then tests offline. Exact PR and merged CI must be checked separately.

## Next

Unify storage interface, qualify true competing writes and fault cases, add PostgreSQL parity, independent database epoch authority, authenticated resource access and qualified DAV parsers. Do not connect to live Radicale or Vikunja.
