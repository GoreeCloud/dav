// SPDX-License-Identifier: AGPL-3.0-or-later
//! Native PostgreSQL adapter for an isolated synthetic fixture only.
#![forbid(unsafe_code)]
use goreecloud_dav_core::{
    check_id, check_uid, Change, Condition, Error as Domain, Kind, Resource, Scope,
};
use postgres::{Client, Config, IsolationLevel, NoTls, Transaction};
use std::{path::Path, time::Duration};

#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Domain(Domain),
    Storage,
    WrongDatabase,
    OutcomeUnknown,
}
impl From<Domain> for Error {
    fn from(e: Domain) -> Self {
        Self::Domain(e)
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
    client: Client,
    epoch: i64,
}

fn sql_error(e: postgres::Error) -> Error {
    match e.code().map(|c| c.code()) {
        Some("GC101") => Domain::InvalidId.into(),
        Some("GC102") => Domain::NotFound.into(),
        Some("GC103") => Domain::Conflict.into(),
        Some("GC104") => Domain::Precondition.into(),
        Some("GC105") => Domain::Quota.into(),
        Some("GC106") => Domain::InvalidCursor.into(),
        Some("GC107") => Domain::ExpiredCursor.into(),
        Some("22003") => Domain::Exhausted.into(),
        _ => Error::Storage,
    }
}
fn rev(n: i64) -> Result<u64> {
    u64::try_from(n).map_err(|_| Error::Storage)
}
fn sequence(tx: &mut Transaction<'_>, s: &Scope, epoch: i64) -> Result<i64> {
    let actual: i64 = tx
        .query_one("SELECT epoch FROM dav.meta WHERE singleton", &[])
        .map_err(sql_error)?
        .get(0);
    if actual != epoch {
        return Err(Error::WrongDatabase);
    }
    Ok(tx
        .query_opt(
            "SELECT seq FROM dav.collections WHERE account=$1 AND name=$2",
            &[&s.account(), &s.collection()],
        )
        .map_err(sql_error)?
        .ok_or(Domain::NotFound)?
        .get(0))
}
impl Store {
    /// Trusted, owner-private Unix socket directory for the harness-created database.
    /// Never accepts a host, DSN, arbitrary SQL, or user-supplied credentials.
    pub fn connect_fixture(socket: &Path, epoch: i64) -> Result<Self> {
        if epoch <= 0
            || !socket.is_absolute()
            || socket.file_name().and_then(|x| x.to_str()) != Some("socket")
        {
            return Err(Error::WrongDatabase);
        }
        use std::os::unix::fs::PermissionsExt;
        let parent = socket.parent().ok_or(Error::WrongDatabase)?;
        let meta = std::fs::symlink_metadata(parent).map_err(|_| Error::WrongDatabase)?;
        let socket_meta = std::fs::symlink_metadata(socket).map_err(|_| Error::WrongDatabase)?;
        if !meta.is_dir()
            || meta.permissions().mode() & 0o777 != 0o700
            || !socket_meta.is_dir()
            || !parent
                .file_name()
                .and_then(|x| x.to_str())
                .is_some_and(|x| x.starts_with("dav-native-fixture."))
        {
            return Err(Error::WrongDatabase);
        }
        let mut config = Config::new();
        config
            .host_path(socket)
            .user("postgres")
            .dbname("dav_fixture")
            .connect_timeout(Duration::from_secs(3));
        let mut client = config.connect(NoTls).map_err(sql_error)?;
        client
            .batch_execute(
                "SET statement_timeout='5s'; SET lock_timeout='3s'; SET search_path=pg_catalog;",
            )
            .map_err(sql_error)?;
        let name: String = client
            .query_one("SELECT current_database()", &[])
            .map_err(sql_error)?
            .get(0);
        let actual: i64 = client
            .query_one("SELECT epoch FROM dav.meta WHERE singleton", &[])
            .map_err(sql_error)?
            .get(0);
        if name != "dav_fixture" || actual != epoch {
            return Err(Error::WrongDatabase);
        }
        Ok(Self { client, epoch })
    }
    pub fn create_collection(&mut self, s: &Scope, k: Kind) -> Result<()> {
        let kind: i32 = match k {
            Kind::Calendar => 0,
            Kind::AddressBook => 1,
            Kind::Tasks => 2,
        };
        let mut tx = self.client.transaction().map_err(sql_error)?;
        tx.execute(
            "SELECT dav.create_collection($1,$2,$3)",
            &[&s.account(), &s.collection(), &kind],
        )
        .map_err(sql_error)?;
        tx.commit().map_err(|_| Error::OutcomeUnknown)
    }
    pub fn put(
        &mut self,
        s: &Scope,
        h: &str,
        u: &str,
        p: &[u8],
        condition: Condition,
    ) -> Result<u64> {
        check_id(h)?;
        check_uid(u)?;
        if p.is_empty() || p.len() > 1048576 {
            return Err(Domain::InvalidPayload.into());
        }
        let expected = match condition {
            Condition::Create => None,
            Condition::Match(n) => Some(i64::try_from(n).map_err(|_| Domain::Precondition)?),
        };
        self.mutate(s, h, Some(u), Some(p), expected, false)
    }
    pub fn delete(&mut self, s: &Scope, h: &str, expected: u64) -> Result<u64> {
        check_id(h)?;
        self.mutate(
            s,
            h,
            None,
            None,
            Some(i64::try_from(expected).map_err(|_| Domain::Precondition)?),
            true,
        )
    }
    fn mutate(
        &mut self,
        s: &Scope,
        h: &str,
        u: Option<&str>,
        p: Option<&[u8]>,
        expected: Option<i64>,
        remove: bool,
    ) -> Result<u64> {
        let mut tx = self.client.transaction().map_err(sql_error)?;
        let n: i64 = tx
            .query_one(
                "SELECT dav.mutate($1,$2,$3,$4,$5,$6,$7)",
                &[
                    &s.account(),
                    &s.collection(),
                    &h,
                    &u,
                    &p,
                    &expected,
                    &remove,
                ],
            )
            .map_err(sql_error)?
            .get(0);
        let n = rev(n)?;
        tx.commit().map_err(|_| Error::OutcomeUnknown)?;
        Ok(n)
    }
    pub fn snapshot(&mut self, s: &Scope) -> Result<Snapshot> {
        let mut tx = self
            .client
            .build_transaction()
            .isolation_level(IsolationLevel::RepeatableRead)
            .read_only(true)
            .start()
            .map_err(sql_error)?;
        let seq = sequence(&mut tx, s, self.epoch)?;
        let rows=tx.query("SELECT href,uid,payload,rev FROM dav.resources WHERE account=$1 AND collection=$2 ORDER BY href COLLATE \"C\"",&[&s.account(),&s.collection()]).map_err(sql_error)?;
        let mut resources = Vec::with_capacity(rows.len());
        for r in rows {
            resources.push((
                r.get(0),
                Resource {
                    uid: r.get(1),
                    payload: r.get(2),
                    revision: rev(r.get(3))?,
                },
            ));
        }
        tx.commit().map_err(sql_error)?;
        Ok(Snapshot {
            resources,
            cursor: Cursor {
                scope: s.clone(),
                epoch: self.epoch,
                seq,
            },
        })
    }
    pub fn changes(&mut self, s: &Scope, cursor: &Cursor) -> Result<Delta> {
        if &cursor.scope != s || cursor.epoch != self.epoch {
            return Err(Domain::InvalidCursor.into());
        }
        let mut tx = self
            .client
            .build_transaction()
            .isolation_level(IsolationLevel::RepeatableRead)
            .read_only(true)
            .start()
            .map_err(sql_error)?;
        let seq = sequence(&mut tx, s, self.epoch)?;
        let rows = tx
            .query(
                "SELECT rev,href,deleted FROM dav.delta($1,$2,$3,$4)",
                &[&s.account(), &s.collection(), &self.epoch, &cursor.seq],
            )
            .map_err(sql_error)?;
        let mut changes = Vec::with_capacity(rows.len());
        for r in rows {
            changes.push(Change {
                revision: rev(r.get(0))?,
                href: r.get(1),
                deleted: r.get(2),
            });
        }
        tx.commit().map_err(sql_error)?;
        Ok(Delta {
            changes,
            cursor: Cursor {
                scope: s.clone(),
                epoch: self.epoch,
                seq,
            },
        })
    }
}
