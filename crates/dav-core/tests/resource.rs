use goreecloud_dav_core::{Condition, Error, Kind, Scope, Store};

fn fixture() -> (Store, Scope) {
    let mut store = Store::new(1).unwrap();
    let scope = Scope::new("synthetic", "calendar").unwrap();
    store.create_collection(&scope, Kind::Calendar).unwrap();
    (store, scope)
}
#[test]
fn preserves_raw_payload_and_uid() {
    let (mut s, c) = fixture();
    let bytes = b"BEGIN:VCALENDAR\r\nX-UNKNOWN:keep me\r\nEND:VCALENDAR\r\n";
    let rev = s
        .put(&c, "a.ics", "uid-1", bytes, Condition::Create)
        .unwrap();
    let r = s.get(&c, "a.ics").unwrap();
    assert_eq!(r.payload, bytes);
    assert_eq!(r.uid, "uid-1");
    assert_eq!(r.revision, rev);
    assert_eq!(s.kind(&c), Ok(Kind::Calendar));
}
#[test]
fn stale_and_unconditional_mutations_fail_without_changes() {
    let (mut s, c) = fixture();
    let v1 = s.put(&c, "a", "uid", b"one", Condition::Create).unwrap();
    let v2 = s.put(&c, "a", "uid", b"two", Condition::Match(v1)).unwrap();
    let snap = s.snapshot(&c).unwrap();
    assert_eq!(
        s.put(&c, "a", "uid", b"bad", Condition::Match(v1)),
        Err(Error::Precondition)
    );
    assert_eq!(
        s.put(&c, "a", "uid", b"bad", Condition::Create),
        Err(Error::Precondition)
    );
    assert_eq!(s.delete(&c, "a", v1), Err(Error::Precondition));
    assert_eq!(
        s.put(&c, "missing", "other", b"bad", Condition::Match(v2)),
        Err(Error::Precondition)
    );
    assert_eq!(s.snapshot(&c).unwrap(), snap);
}
#[test]
fn uid_collision_and_identity_change_rejected() {
    let (mut s, c) = fixture();
    let v = s.put(&c, "a", "same", b"a", Condition::Create).unwrap();
    assert_eq!(
        s.put(&c, "b", "same", b"b", Condition::Create),
        Err(Error::Conflict)
    );
    assert_eq!(
        s.put(&c, "a", "changed", b"b", Condition::Match(v)),
        Err(Error::Conflict)
    );
}
#[test]
fn journal_tracks_create_edit_delete_and_recreate() {
    let (mut s, c) = fixture();
    let start = s.snapshot(&c).unwrap().cursor;
    let a = s.put(&c, "a", "id", b"a", Condition::Create).unwrap();
    let b = s.put(&c, "a", "id", b"b", Condition::Match(a)).unwrap();
    let del = s.delete(&c, "a", b).unwrap();
    assert_eq!(s.get(&c, "a"), Err(Error::NotFound));
    let recreated = s.put(&c, "a", "id", b"c", Condition::Create).unwrap();
    let delta = s.changes(&c, &start).unwrap();
    assert_eq!(
        delta
            .changes
            .iter()
            .map(|x| (x.revision, x.deleted))
            .collect::<Vec<_>>(),
        vec![(a, false), (b, false), (del, true), (recreated, false)]
    );
    assert!(s.changes(&c, &delta.cursor).unwrap().changes.is_empty());
    assert_eq!(s.delete(&c, "a", b), Err(Error::Precondition));
}
#[test]
fn scope_and_epoch_isolation() {
    let (mut s, c) = fixture();
    let other = Scope::new("another", "calendar").unwrap();
    let same_account = Scope::new("synthetic", "other").unwrap();
    s.create_collection(&other, Kind::AddressBook).unwrap();
    s.create_collection(&same_account, Kind::Tasks).unwrap();
    let v = s
        .put(&c, "a", "uid", b"private", Condition::Create)
        .unwrap();
    let token = s.snapshot(&c).unwrap().cursor;
    assert_eq!(s.get(&other, "a"), Err(Error::NotFound));
    assert_eq!(s.delete(&other, "a", v), Err(Error::NotFound));
    assert_eq!(s.changes(&other, &token), Err(Error::InvalidCursor));
    assert_eq!(s.changes(&same_account, &token), Err(Error::InvalidCursor));
    let mut restarted = Store::new(2).unwrap();
    restarted.create_collection(&c, Kind::Calendar).unwrap();
    assert_eq!(restarted.changes(&c, &token), Err(Error::InvalidCursor));
}
#[test]
fn bounded_change_history_requires_rebootstrap() {
    let (mut s, c) = fixture();
    let start = s.snapshot(&c).unwrap().cursor;
    let mut rev = s.put(&c, "a", "uid", b"a", Condition::Create).unwrap();
    let retained_boundary = s.snapshot(&c).unwrap().cursor;
    for _ in 0..1024 {
        rev = s.put(&c, "a", "uid", b"a", Condition::Match(rev)).unwrap();
    }
    assert_eq!(s.changes(&c, &start), Err(Error::ExpiredCursor));
    assert_eq!(
        s.changes(&c, &retained_boundary).unwrap().changes.len(),
        1024
    );
}
#[test]
fn rejects_unsafe_identifiers_and_invalid_payloads() {
    let (mut s, c) = fixture();
    for invalid in ["", ".", "..", "../x", "a/b", "a%2fb", "a\\b", "a\n"] {
        assert_eq!(Scope::new(invalid, "c"), Err(Error::InvalidId));
        assert_eq!(
            s.put(&c, invalid, "id", b"x", Condition::Create),
            Err(Error::InvalidId)
        );
    }
    assert_eq!(
        s.put(&c, "a", "bad\nuid", b"x", Condition::Create),
        Err(Error::InvalidId)
    );
    assert_eq!(
        s.put(&c, "a", "id", b"", Condition::Create),
        Err(Error::InvalidPayload)
    );
    assert_eq!(
        s.put(&c, "a", "id", &vec![0; 1024 * 1024 + 1], Condition::Create),
        Err(Error::InvalidPayload)
    );
    assert!(s.snapshot(&c).unwrap().resources.is_empty());
}
#[test]
fn collection_and_resource_quotas() {
    let (mut s, c) = fixture();
    assert_eq!(s.create_collection(&c, Kind::Tasks), Err(Error::Conflict));
    for i in 0..31 {
        s.create_collection(
            &Scope::new("synthetic", &format!("c{i}")).unwrap(),
            Kind::Tasks,
        )
        .unwrap();
    }
    assert_eq!(
        s.create_collection(&Scope::new("synthetic", "overflow").unwrap(), Kind::Tasks),
        Err(Error::Quota)
    );
    for i in 0..256 {
        s.put(
            &c,
            &format!("r{i}"),
            &format!("uid{i}"),
            b"x",
            Condition::Create,
        )
        .unwrap();
    }
    assert_eq!(
        s.put(&c, "overflow", "new", b"x", Condition::Create),
        Err(Error::Quota)
    );
}
#[test]
fn total_byte_quota_is_released_on_delete_and_shrink() {
    let (mut s, c) = fixture();
    let large = vec![0; 1024 * 1024];
    for i in 0..16 {
        s.put(
            &c,
            &format!("r{i}"),
            &format!("uid{i}"),
            &large,
            Condition::Create,
        )
        .unwrap();
    }
    assert_eq!(
        s.put(&c, "extra", "extra", b"x", Condition::Create),
        Err(Error::Quota)
    );
    let rev = s.get(&c, "r0").unwrap().revision;
    let shrunk = s
        .put(&c, "r0", "uid0", b"x", Condition::Match(rev))
        .unwrap();
    s.put(&c, "extra", "extra", b"x", Condition::Create)
        .unwrap();
    s.delete(&c, "r0", shrunk).unwrap();
    s.put(
        &c,
        "another",
        "another",
        &vec![0; 1024 * 1024 - 1],
        Condition::Create,
    )
    .unwrap();
}
