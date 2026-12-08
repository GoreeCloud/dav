// SPDX-License-Identifier: AGPL-3.0-or-later
//! Run through the isolated fixture script, never against production.
use goreecloud_dav_core::{Condition, Error as Domain, Kind, Scope, Store as Memory};
use goreecloud_dav_postgres::{Error as PgError, Store as Pg};
use goreecloud_dav_sqlite::{Error as SqliteError, Store as Sqlite};
use std::path::PathBuf;
fn main() {
    let root = PathBuf::from(
        std::env::args_os()
            .nth(1)
            .expect("private fixture directory"),
    );
    let socket = root.join("socket");
    let sqlite = root.join("parity.db");
    std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&sqlite)
        .unwrap();
    let mut m = Memory::new(42).unwrap();
    let mut s = Sqlite::initialize(&sqlite, 42).unwrap();
    let mut p = Pg::connect_fixture(&socket, 42).unwrap();
    let c = Scope::new("parity", "calendar").unwrap();
    let b = Scope::new("other", "calendar").unwrap();
    for x in [&c, &b] {
        m.create_collection(x, Kind::Calendar).unwrap();
        s.create_collection(x, Kind::Calendar).unwrap();
        p.create_collection(x, Kind::Calendar).unwrap();
    }
    let m0 = m.snapshot(&c).unwrap();
    let s0 = s.snapshot(&c).unwrap();
    let p0 = p.snapshot(&c).unwrap();
    let bytes = b"BEGIN:VCALENDAR\r\nX-RAW:unknown\r\nEND:VCALENDAR\r\n";
    let n = m
        .put(&c, "a.ics", "uid-1", bytes, Condition::Create)
        .unwrap();
    assert_eq!(
        s.put(&c, "a.ics", "uid-1", bytes, Condition::Create)
            .unwrap(),
        n
    );
    assert_eq!(
        p.put(&c, "a.ics", "uid-1", bytes, Condition::Create)
            .unwrap(),
        n
    );
    assert_eq!(
        p.snapshot(&c).unwrap().resources,
        m.snapshot(&c).unwrap().resources
    );
    assert_eq!(
        s.snapshot(&c).unwrap().resources,
        m.snapshot(&c).unwrap().resources
    );
    assert_eq!(
        p.put(&c, "a.ics", "uid-1", b"stale", Condition::Match(0)),
        Err(PgError::Domain(Domain::Precondition))
    );
    assert_eq!(
        s.put(&c, "a.ics", "uid-1", b"stale", Condition::Match(0)),
        Err(SqliteError::Domain(Domain::Precondition))
    );
    assert_eq!(
        m.put(&c, "a.ics", "uid-1", b"stale", Condition::Match(0)),
        Err(Domain::Precondition)
    );
    assert_eq!(
        p.put(&c, "b.ics", "uid-1", b"dup", Condition::Create),
        Err(PgError::Domain(Domain::Conflict))
    );
    assert_eq!(
        p.put(&c, "b.ics", "bad\u{0085}", b"x", Condition::Create),
        Err(PgError::Domain(Domain::InvalidId))
    );
    assert_eq!(
        p.put(&c, "b.ics", "uid-2", b"", Condition::Create),
        Err(PgError::Domain(Domain::InvalidPayload))
    );
    assert_eq!(
        p.changes(&b, &p0.cursor),
        Err(PgError::Domain(Domain::InvalidCursor))
    );
    assert!(p.snapshot(&b).unwrap().resources.is_empty());
    let n2 = m
        .put(&c, "a.ics", "uid-1", b"updated", Condition::Match(n))
        .unwrap();
    assert_eq!(
        s.put(&c, "a.ics", "uid-1", b"updated", Condition::Match(n))
            .unwrap(),
        n2
    );
    assert_eq!(
        p.put(&c, "a.ics", "uid-1", b"updated", Condition::Match(n))
            .unwrap(),
        n2
    );
    assert_eq!(m.delete(&c, "a.ics", n2).unwrap(), 3);
    assert_eq!(s.delete(&c, "a.ics", n2).unwrap(), 3);
    assert_eq!(p.delete(&c, "a.ics", n2).unwrap(), 3);
    assert_eq!(
        p.changes(&c, &p0.cursor).unwrap().changes,
        m.changes(&c, &m0.cursor).unwrap().changes
    );
    assert_eq!(
        s.changes(&c, &s0.cursor).unwrap().changes,
        m.changes(&c, &m0.cursor).unwrap().changes
    );
    drop(p);
    let mut p = Pg::connect_fixture(&socket, 42).unwrap();
    assert!(p.snapshot(&c).unwrap().resources.is_empty());
    assert_eq!(
        p.changes(&c, &p0.cursor).unwrap().changes,
        m.changes(&c, &m0.cursor).unwrap().changes
    );
    assert_eq!(
        p.put(&c, "a.ics", "uid-1", b"recreated", Condition::Create)
            .unwrap(),
        4
    );
    assert_eq!(
        s.put(&c, "a.ics", "uid-1", b"recreated", Condition::Create)
            .unwrap(),
        4
    );
    assert_eq!(
        m.put(&c, "a.ics", "uid-1", b"recreated", Condition::Create)
            .unwrap(),
        4
    );
    assert_eq!(
        p.snapshot(&c).unwrap().resources,
        m.snapshot(&c).unwrap().resources
    );
    assert_eq!(
        s.snapshot(&c).unwrap().resources,
        m.snapshot(&c).unwrap().resources
    );
    assert!(matches!(
        Pg::connect_fixture(&socket, 43),
        Err(PgError::WrongDatabase)
    ));
    println!("Native PostgreSQL / SQLite / memory parity scenarios passed");
}
