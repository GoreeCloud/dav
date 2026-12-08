// SPDX-License-Identifier: AGPL-3.0-or-later
//! Restricted synthetic HTTP conditional mutation profile, not full DAV conformance.
use crate::{request::ResourceTarget, Condition, Store};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    InvalidCondition,
}

fn prefix(store: &Store, target: &ResourceTarget) -> String {
    format!(
        "\"gc2:{}:{}:{}:{}:",
        store.epoch,
        target.scope().account(),
        target.scope().collection(),
        target.href()
    )
}

pub fn etag(store: &Store, target: &ResourceTarget, revision: u64) -> Result<String, Error> {
    if revision == 0 {
        return Err(Error::InvalidCondition);
    }
    Ok(format!("{}{revision}\"", prefix(store, target)))
}

/// Accept exactly one create precondition or one exact strong revision tag.
/// Header instances must be supplied separately; duplicate/list/weak/wildcard
/// match conditions are rejected in this intentionally limited profile.
/// Identity and ACL checks and atomic storage enforcement are external.
pub fn put_condition(
    store: &Store,
    target: &ResourceTarget,
    if_match: &[&str],
    if_none_match: &[&str],
) -> Result<Condition, Error> {
    match (if_match, if_none_match) {
        ([], ["*"]) => Ok(Condition::Create),
        ([tag], []) => parse_match(store, target, tag).map(Condition::Match),
        _ => Err(Error::InvalidCondition),
    }
}

pub fn delete_condition(
    store: &Store,
    target: &ResourceTarget,
    if_match: &[&str],
    if_none_match: &[&str],
) -> Result<u64, Error> {
    match (if_match, if_none_match) {
        ([tag], []) => parse_match(store, target, tag),
        _ => Err(Error::InvalidCondition),
    }
}

fn parse_match(store: &Store, target: &ResourceTarget, tag: &str) -> Result<u64, Error> {
    if tag.len() > 440 {
        return Err(Error::InvalidCondition);
    }
    let prefix = prefix(store, target);
    let value = tag
        .strip_prefix(&prefix)
        .and_then(|s| s.strip_suffix('"'))
        .ok_or(Error::InvalidCondition)?;
    if value.is_empty() || value.starts_with('0') || !value.bytes().all(|b| b.is_ascii_digit()) {
        return Err(Error::InvalidCondition);
    }
    value.parse::<u64>().map_err(|_| Error::InvalidCondition)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{request::parse_resource_target, Kind, Store};

    #[test]
    fn exact_target_and_atomic_storage_condition() {
        let target = parse_resource_target("alice", "/dav/alice/tasks/a.ics").unwrap();
        let mut store = Store::new(1).unwrap();
        store
            .create_collection(target.scope(), Kind::Tasks)
            .unwrap();
        let create = put_condition(&store, &target, &[], &["*"]).unwrap();
        let rev = store
            .put(target.scope(), target.href(), "uid", b"fixture", create)
            .unwrap();
        let tag = etag(&store, &target, rev).unwrap();
        let update = put_condition(&store, &target, &[&tag], &[]).unwrap();
        store
            .put(target.scope(), target.href(), "uid", b"changed", update)
            .unwrap();
        let stale = delete_condition(&store, &target, &[&tag], &[]).unwrap();
        assert_eq!(
            store.delete(target.scope(), target.href(), stale),
            Err(crate::Error::Precondition)
        );
        let other = parse_resource_target("alice", "/dav/alice/tasks/b.ics").unwrap();
        assert_eq!(
            put_condition(&store, &other, &[&tag], &[]),
            Err(Error::InvalidCondition)
        );
    }

    #[test]
    fn same_revision_after_restore_refuses_old_epoch_tag() {
        let target = parse_resource_target("alice", "/dav/alice/tasks/a.ics").unwrap();
        let mut old = Store::new(1).unwrap();
        let mut restored = Store::new(2).unwrap();
        for store in [&mut old, &mut restored] {
            store
                .create_collection(target.scope(), Kind::Tasks)
                .unwrap();
            store
                .put(
                    target.scope(),
                    target.href(),
                    "uid",
                    b"fixture",
                    Condition::Create,
                )
                .unwrap();
        }
        let tag = etag(&old, &target, 1).unwrap();
        assert_eq!(
            put_condition(&restored, &target, &[&tag], &[]),
            Err(Error::InvalidCondition)
        );
        assert_eq!(
            delete_condition(&restored, &target, &[&tag], &[]),
            Err(Error::InvalidCondition)
        );
        let fresh = etag(&restored, &target, 1).unwrap();
        assert_eq!(
            put_condition(&restored, &target, &[&fresh], &[]),
            Ok(Condition::Match(1))
        );
        assert_eq!(
            restored
                .get(target.scope(), target.href())
                .unwrap()
                .revision,
            1
        );
    }

    #[test]
    fn unsupported_and_ambiguous_conditions_refused() {
        let store = Store::new(1).unwrap();
        let target = parse_resource_target("alice", "/dav/alice/tasks/a").unwrap();
        let tag = etag(&store, &target, u64::MAX).unwrap();
        assert_eq!(
            delete_condition(&store, &target, &[&tag], &[]),
            Ok(u64::MAX)
        );
        assert_eq!(etag(&store, &target, 0), Err(Error::InvalidCondition));
        for value in [
            "*",
            "\"gc1:alice:tasks:a:1\"",
            "W/\"gc2:1:alice:tasks:a:1\"",
            "\"gc2:1:alice:tasks:a:01\"",
            "\"gc2:1:alice:tasks:a:0\"",
            "\"gc2:1:alice:tasks:a:18446744073709551616\"",
            "\"gc2:1:alice:other:a:1\"",
            "\"gc2:1:alice:tasks:a:1\", \"other\"",
        ] {
            assert_eq!(
                put_condition(&store, &target, &[value], &[]),
                Err(Error::InvalidCondition)
            );
        }
        assert!(put_condition(&store, &target, &[], &[]).is_err());
        assert!(put_condition(&store, &target, &[&tag, &tag], &[]).is_err());
        assert!(put_condition(&store, &target, &[&tag], &["*"]).is_err());
        assert!(delete_condition(&store, &target, &[], &["*"]).is_err());
    }
}
