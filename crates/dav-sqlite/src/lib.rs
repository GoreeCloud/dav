// SPDX-License-Identifier: AGPL-3.0-or-later
//! Isolated SQLite development adapter. Trusted locally created synthetic databases only.
#![forbid(unsafe_code)]
use goreecloud_dav_core::{
    check_id, check_uid, Change, Condition, Error as CoreError, Kind, Resource, Scope,
};
use rusqlite::{
    params, Connection, OpenFlags, OptionalExtension, Transaction, TransactionBehavior,
};
use std::{path::Path, time::Duration};
const MAX_BYTES: i64 = 16 * 1024 * 1024;
const MAX_HISTORY: i64 = 1024;
#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Domain(CoreError),
    Storage,
    WrongDatabase,
}
impl From<CoreError> for Error {
    fn from(e: CoreError) -> Self {
        Self::Domain(e)
    }
}
impl From<rusqlite::Error> for Error {
    fn from(_: rusqlite::Error) -> Self {
        Self::Storage
    }
}
type Result<T> = std::result::Result<T, Error>;
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Cursor {
    scope: Scope,
    epoch: i64,
    seq: i64,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Snapshot {
    pub resources: Vec<(String, Resource)>,
    pub cursor: Cursor,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Delta {
    pub changes: Vec<Change>,
    pub cursor: Cursor,
}
pub struct Store {
    db: Connection,
    epoch: i64,
}
fn revision(row: &rusqlite::Row<'_>, index: usize) -> rusqlite::Result<u64> {
    let value: i64 = row.get(index)?;
    u64::try_from(value).map_err(|_| rusqlite::Error::IntegralValueOutOfRange(index, value))
}
fn configure(db: &Connection) -> Result<()> {
    db.busy_timeout(Duration::from_secs(2))?;
    db.execute_batch(
        "PRAGMA foreign_keys=ON; PRAGMA trusted_schema=OFF; PRAGMA synchronous=FULL;",
    )?;
    Ok(())
}
fn kind_number(kind: Kind) -> i64 {
    match kind {
        Kind::Calendar => 0,
        Kind::AddressBook => 1,
        Kind::Tasks => 2,
    }
}
fn seq(tx: &Transaction<'_>, scope: &Scope) -> Result<i64> {
    tx.query_row(
        "SELECT seq FROM collections WHERE account=?1 AND name=?2",
        params![scope.account(), scope.collection()],
        |r| r.get(0),
    )
    .optional()?
    .ok_or(CoreError::NotFound.into())
}
fn existing(tx: &Transaction<'_>, s: &Scope, href: &str) -> Result<Option<Resource>> {
    Ok(tx
        .query_row(
            "SELECT uid,payload,rev FROM resources WHERE account=?1 AND collection=?2 AND href=?3",
            params![s.account(), s.collection(), href],
            |r| {
                Ok(Resource {
                    uid: r.get(0)?,
                    payload: r.get(1)?,
                    revision: revision(r, 2)?,
                })
            },
        )
        .optional()?)
}
fn advance(
    tx: &Transaction<'_>,
    s: &Scope,
    current: i64,
    href: &str,
    deleted: bool,
) -> Result<i64> {
    let next = current.checked_add(1).ok_or(CoreError::Exhausted)?;
    tx.execute(
        "UPDATE collections SET seq=?3 WHERE account=?1 AND name=?2",
        params![s.account(), s.collection(), next],
    )?;
    tx.execute(
        "INSERT INTO changes VALUES (?1,?2,?3,?4,?5)",
        params![s.account(), s.collection(), next, href, deleted],
    )?;
    tx.execute(
        "DELETE FROM changes WHERE account=?1 AND collection=?2 AND rev<=?3",
        params![
            s.account(),
            s.collection(),
            next.saturating_sub(MAX_HISTORY)
        ],
    )?;
    Ok(next)
}
impl Store {
    /// Caller supplies an exclusively created empty private file.
    pub fn initialize(path: &Path, epoch: i64) -> Result<Self> {
        if epoch <= 0 {
            return Err(CoreError::InvalidCursor.into());
        }
        let mut db = Connection::open_with_flags(
            path,
            OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NO_MUTEX,
        )?;
        configure(&db)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let version: i64 = tx.query_row("PRAGMA user_version", [], |r| r.get(0))?;
        let count: i64 = tx.query_row("SELECT count(*) FROM sqlite_schema", [], |r| r.get(0))?;
        let app: i64 = tx.query_row("PRAGMA application_id", [], |r| r.get(0))?;
        if version != 0 || count != 0 || app != 0 {
            return Err(Error::WrongDatabase);
        }
        tx.execute_batch(include_str!("schema.sql"))?;
        tx.execute("INSERT INTO metadata VALUES (1,?1)", [epoch])?;
        tx.commit()?;
        Ok(Self { db, epoch })
    }
    /// Reopen a trusted database with its expected epoch, never arbitrary uploaded files.
    pub fn reopen(path: &Path, epoch: i64) -> Result<Self> {
        let db = Connection::open_with_flags(
            path,
            OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NO_MUTEX,
        )?;
        configure(&db)?;
        let version: i64 = db.query_row("PRAGMA user_version", [], |r| r.get(0))?;
        let app: i64 = db.query_row("PRAGMA application_id", [], |r| r.get(0))?;
        if version != 1 || app != 1195590742 || epoch <= 0 {
            return Err(Error::WrongDatabase);
        }
        let actual: i64 =
            db.query_row("SELECT epoch FROM metadata WHERE singleton=1", [], |r| {
                r.get(0)
            })?;
        if actual != epoch {
            return Err(Error::WrongDatabase);
        }
        Ok(Self { db, epoch })
    }
    pub fn create_collection(&mut self, s: &Scope, kind: Kind) -> Result<()> {
        let tx = self
            .db
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        match seq(&tx, s) {
            Ok(_) => return Err(CoreError::Conflict.into()),
            Err(Error::Domain(CoreError::NotFound)) => (),
            Err(e) => return Err(e),
        }
        let count: i64 = tx.query_row("SELECT count(*) FROM collections", [], |r| r.get(0))?;
        if count >= 32 {
            return Err(CoreError::Quota.into());
        }
        tx.execute(
            "INSERT INTO collections(account,name,kind) VALUES (?1,?2,?3)",
            params![s.account(), s.collection(), kind_number(kind)],
        )?;
        tx.commit()?;
        Ok(())
    }
    pub fn put(
        &mut self,
        s: &Scope,
        href: &str,
        uid: &str,
        payload: &[u8],
        condition: Condition,
    ) -> Result<u64> {
        check_id(href)?;
        check_uid(uid)?;
        if payload.is_empty() || payload.len() > 1048576 {
            return Err(CoreError::InvalidPayload.into());
        }
        let tx = self
            .db
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let current = seq(&tx, s)?;
        let old = existing(&tx, s, href)?;
        match (condition, &old) {
            (Condition::Create, None) => (),
            (Condition::Match(v), Some(r)) if v == r.revision => (),
            _ => return Err(CoreError::Precondition.into()),
        }
        let duplicate:bool=tx.query_row("SELECT EXISTS(SELECT 1 FROM resources WHERE account=?1 AND collection=?2 AND uid=?3 AND href<>?4)",params![s.account(),s.collection(),uid,href],|r|r.get(0))?;
        if duplicate || old.as_ref().is_some_and(|r| r.uid != uid) {
            return Err(CoreError::Conflict.into());
        }
        let count: i64 = tx.query_row(
            "SELECT count(*) FROM resources WHERE account=?1 AND collection=?2",
            params![s.account(), s.collection()],
            |r| r.get(0),
        )?;
        let total: i64 = tx.query_row(
            "SELECT coalesce(sum(length(payload)),0) FROM resources",
            [],
            |r| r.get(0),
        )?;
        if (old.is_none() && count >= 256)
            || total - old.as_ref().map_or(0, |r| r.payload.len() as i64) + payload.len() as i64
                > MAX_BYTES
        {
            return Err(CoreError::Quota.into());
        }
        let next = advance(&tx, s, current, href, false)?;
        tx.execute("INSERT INTO resources VALUES (?1,?2,?3,?4,?5,?6) ON CONFLICT(account,collection,href) DO UPDATE SET payload=excluded.payload,rev=excluded.rev",params![s.account(),s.collection(),href,uid,payload,next])?;
        tx.commit()?;
        Ok(next as u64)
    }
    pub fn delete(&mut self, s: &Scope, href: &str, expected: u64) -> Result<u64> {
        check_id(href)?;
        let tx = self
            .db
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let current = seq(&tx, s)?;
        let r = existing(&tx, s, href)?.ok_or(CoreError::NotFound)?;
        if r.revision != expected {
            return Err(CoreError::Precondition.into());
        }
        let next = advance(&tx, s, current, href, true)?;
        tx.execute(
            "DELETE FROM resources WHERE account=?1 AND collection=?2 AND href=?3",
            params![s.account(), s.collection(), href],
        )?;
        tx.commit()?;
        Ok(next as u64)
    }
    pub fn snapshot(&mut self, s: &Scope) -> Result<Snapshot> {
        let tx = self.db.transaction()?;
        let current = seq(&tx, s)?;
        let resources = {
            let mut q=tx.prepare("SELECT href,uid,payload,rev FROM resources WHERE account=?1 AND collection=?2 ORDER BY href")?;
            let rows = q.query_map(params![s.account(), s.collection()], |r| {
                Ok((
                    r.get(0)?,
                    Resource {
                        uid: r.get(1)?,
                        payload: r.get(2)?,
                        revision: revision(r, 3)?,
                    },
                ))
            })?;
            rows.collect::<rusqlite::Result<Vec<_>>>()?
        };
        tx.commit()?;
        Ok(Snapshot {
            resources,
            cursor: Cursor {
                scope: s.clone(),
                epoch: self.epoch,
                seq: current,
            },
        })
    }
    pub fn changes(&mut self, s: &Scope, cursor: &Cursor) -> Result<Delta> {
        if cursor.scope != *s || cursor.epoch != self.epoch {
            return Err(CoreError::InvalidCursor.into());
        }
        let tx = self.db.transaction()?;
        let current = seq(&tx, s)?;
        if cursor.seq > current {
            return Err(CoreError::InvalidCursor.into());
        }
        if cursor.seq < current.saturating_sub(MAX_HISTORY).max(0) {
            return Err(CoreError::ExpiredCursor.into());
        }
        let changes = {
            let mut q=tx.prepare("SELECT href,rev,deleted FROM changes WHERE account=?1 AND collection=?2 AND rev>?3 ORDER BY rev")?;
            let rows = q.query_map(params![s.account(), s.collection(), cursor.seq], |r| {
                Ok(Change {
                    href: r.get(0)?,
                    revision: revision(r, 1)?,
                    deleted: r.get(2)?,
                })
            })?;
            rows.collect::<rusqlite::Result<Vec<_>>>()?
        };
        tx.commit()?;
        Ok(Delta {
            changes,
            cursor: Cursor {
                scope: s.clone(),
                epoch: self.epoch,
                seq: current,
            },
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        fs,
        os::unix::fs::{DirBuilderExt, OpenOptionsExt},
        path::PathBuf,
        sync::atomic::{AtomicU64, Ordering},
    };
    static NEXT: AtomicU64 = AtomicU64::new(0);
    struct Fixture {
        dir: PathBuf,
        file: PathBuf,
    }
    impl Fixture {
        fn new() -> Self {
            let dir = std::env::temp_dir().join(format!(
                "gcdav-sqlite-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
            let file = dir.join("fixture.db");
            fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .mode(0o600)
                .open(&file)
                .unwrap();
            Self { dir, file }
        }
        fn open(&self) -> Store {
            Store::initialize(&self.file, 42).unwrap()
        }
    }
    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.dir);
        }
    }
    fn scope() -> Scope {
        Scope::new("synthetic", "calendar").unwrap()
    }
    fn seed(s: &mut Store, c: &Scope) -> u64 {
        s.create_collection(c, Kind::Calendar).unwrap();
        s.put(
            c,
            "a.ics",
            "uid-1",
            b"raw\r\nX-EXAMPLE:preserve\r\n",
            Condition::Create,
        )
        .unwrap()
    }
    #[test]
    fn durable_reopen_and_incremental_deletion() {
        let f = Fixture::new();
        let c = scope();
        let mut s = f.open();
        let v = seed(&mut s, &c);
        let first = s.snapshot(&c).unwrap();
        assert_eq!(
            first.resources[0].1.payload,
            b"raw\r\nX-EXAMPLE:preserve\r\n"
        );
        drop(s);
        let mut s = Store::reopen(&f.file, 42).unwrap();
        assert_eq!(s.snapshot(&c).unwrap(), first);
        let v2 = s
            .put(&c, "a.ics", "uid-1", b"updated", Condition::Match(v))
            .unwrap();
        s.delete(&c, "a.ics", v2).unwrap();
        drop(s);
        let mut s = Store::reopen(&f.file, 42).unwrap();
        let delta = s.changes(&c, &first.cursor).unwrap();
        assert_eq!(delta.changes.len(), 2);
        assert!(delta.changes[1].deleted);
        assert!(s.snapshot(&c).unwrap().resources.is_empty());
        assert!(s.changes(&c, &delta.cursor).unwrap().changes.is_empty());
    }
    #[test]
    fn failed_write_after_journal_update_rolls_back() {
        let f = Fixture::new();
        let c = scope();
        let mut s = f.open();
        let v = seed(&mut s, &c);
        let first = s.snapshot(&c).unwrap();
        s.db.execute_batch("CREATE TRIGGER fail_update BEFORE UPDATE ON resources BEGIN SELECT RAISE(ABORT,'synthetic failure'); END;").unwrap();
        assert_eq!(
            s.put(&c, "a.ics", "uid-1", b"new", Condition::Match(v)),
            Err(Error::Storage)
        );
        assert_eq!(s.snapshot(&c).unwrap(), first);
        assert!(s.changes(&c, &first.cursor).unwrap().changes.is_empty());
        s.db.execute_batch("DROP TRIGGER fail_update;").unwrap();
        assert_eq!(
            s.put(&c, "a.ics", "uid-1", b"new", Condition::Match(v))
                .unwrap(),
            v + 1
        );
    }
    #[test]
    fn two_connections_cannot_overwrite_stale_revision() {
        let f = Fixture::new();
        let c = scope();
        let mut a = f.open();
        let v = seed(&mut a, &c);
        let mut b = Store::reopen(&f.file, 42).unwrap();
        let v2 = a
            .put(&c, "a.ics", "uid-1", b"winner", Condition::Match(v))
            .unwrap();
        assert_eq!(
            b.put(&c, "a.ics", "uid-1", b"loser", Condition::Match(v)),
            Err(CoreError::Precondition.into())
        );
        assert_eq!(
            b.delete(&c, "a.ics", v),
            Err(CoreError::Precondition.into())
        );
        assert_eq!(b.snapshot(&c).unwrap().resources[0].1.revision, v2);
    }
    #[test]
    fn scope_and_uid_constraints() {
        let f = Fixture::new();
        let c = scope();
        let mut s = f.open();
        let v = seed(&mut s, &c);
        let b = Scope::new("other", "calendar").unwrap();
        s.create_collection(&b, Kind::AddressBook).unwrap();
        let snap = s.snapshot(&c).unwrap();
        assert!(s.snapshot(&b).unwrap().resources.is_empty());
        assert_eq!(
            s.changes(&b, &snap.cursor),
            Err(CoreError::InvalidCursor.into())
        );
        assert_eq!(
            s.put(&c, "b.ics", "uid-1", b"x", Condition::Create),
            Err(CoreError::Conflict.into())
        );
        assert_eq!(
            s.put(&c, "a.ics", "changed", b"x", Condition::Match(v)),
            Err(CoreError::Conflict.into())
        );
        assert!(s.put(&b, "a.ics", "uid-1", b"x", Condition::Create).is_ok());
        assert_eq!(s.snapshot(&c).unwrap(), snap);
    }
    #[test]
    fn epoch_and_database_initialization_guards() {
        let f = Fixture::new();
        assert!(matches!(
            Store::reopen(&f.file, 42),
            Err(Error::WrongDatabase)
        ));
        let s = f.open();
        drop(s);
        assert!(matches!(
            Store::initialize(&f.file, 42),
            Err(Error::WrongDatabase)
        ));
        assert!(matches!(
            Store::reopen(&f.file, 43),
            Err(Error::WrongDatabase)
        ));
        assert!(Store::reopen(&f.file, 42).is_ok());
    }
    #[test]
    fn expired_cursor_boundary_persists() {
        let f = Fixture::new();
        let c = scope();
        let mut s = f.open();
        s.create_collection(&c, Kind::Calendar).unwrap();
        let zero = s.snapshot(&c).unwrap().cursor;
        let mut v = s.put(&c, "a", "id", b"x", Condition::Create).unwrap();
        let first = s.snapshot(&c).unwrap().cursor;
        for _ in 0..1024 {
            v = s.put(&c, "a", "id", b"x", Condition::Match(v)).unwrap();
        }
        drop(s);
        let mut s = Store::reopen(&f.file, 42).unwrap();
        assert_eq!(s.changes(&c, &zero), Err(CoreError::ExpiredCursor.into()));
        assert_eq!(s.changes(&c, &first).unwrap().changes.len(), 1024);
    }
    #[test]
    fn quota_and_validation_fail_without_advancing() {
        let f = Fixture::new();
        let c = scope();
        let mut s = f.open();
        s.create_collection(&c, Kind::Calendar).unwrap();
        let payload = vec![7; 1048576];
        for i in 0..16 {
            s.put(
                &c,
                &format!("r{i}"),
                &format!("uid{i}"),
                &payload,
                Condition::Create,
            )
            .unwrap();
        }
        let snap = s.snapshot(&c).unwrap();
        assert_eq!(
            s.put(&c, "extra", "new", b"x", Condition::Create),
            Err(CoreError::Quota.into())
        );
        assert_eq!(
            s.put(&c, "../x", "new", b"x", Condition::Create),
            Err(CoreError::InvalidId.into())
        );
        assert_eq!(
            s.put(&c, "extra", "new", b"", Condition::Create),
            Err(CoreError::InvalidPayload.into())
        );
        assert_eq!(s.snapshot(&c).unwrap(), snap);
        s.delete(&c, "r0", 1).unwrap();
        s.put(&c, "extra", "new", &payload, Condition::Create)
            .unwrap();
    }
    #[test]
    fn abrupt_exit_during_uncommitted_write() {
        use std::process::{exit, Command};
        const KEY: &str = "GC_DAV_SYNTHETIC_CRASH_FIXTURE";
        if let Some(file) = std::env::var_os(KEY) {
            let file = PathBuf::from(file);
            assert_eq!(file.file_name().unwrap(), "fixture.db");
            assert!(file
                .parent()
                .unwrap()
                .file_name()
                .unwrap()
                .to_string_lossy()
                .starts_with("gcdav-sqlite-"));
            let mut s = Store::reopen(&file, 42).unwrap();
            s.db.execute_batch("PRAGMA cache_size=1; PRAGMA cache_spill=ON;")
                .unwrap();
            let tx =
                s.db.transaction_with_behavior(TransactionBehavior::Immediate)
                    .unwrap();
            let c = scope();
            let v = advance(&tx, &c, 1, "a.ics", false).unwrap();
            tx.execute("UPDATE resources SET payload=?1,rev=?2 WHERE account=?3 AND collection=?4 AND href=?5",
                params![vec![9u8;1048576], v, c.account(), c.collection(), "a.ics"]).unwrap();
            exit(77); // synthetic process termination: no transaction or connection destructor
        }
        let f = Fixture::new();
        let c = scope();
        let mut s = f.open();
        seed(&mut s, &c);
        let before = s.snapshot(&c).unwrap();
        drop(s);
        let result = Command::new(std::env::current_exe().unwrap())
            .args([
                "--exact",
                "tests::abrupt_exit_during_uncommitted_write",
                "--nocapture",
            ])
            .env(KEY, &f.file)
            .output()
            .unwrap();
        assert_eq!(result.status.code(), Some(77));
        let mut s = Store::reopen(&f.file, 42).unwrap();
        assert_eq!(s.snapshot(&c).unwrap(), before);
        assert!(s.changes(&c, &before.cursor).unwrap().changes.is_empty());
        assert_eq!(
            s.put(&c, "a.ics", "uid-1", b"committed", Condition::Match(1))
                .unwrap(),
            2
        );
    }
    #[test]
    fn native_sqlite_version() {
        assert_eq!(rusqlite::version(), "3.54.1");
    }
}
