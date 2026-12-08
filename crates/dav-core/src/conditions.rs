// SPDX-License-Identifier: AGPL-3.0-or-later
//! Restricted synthetic HTTP conditional mutation profile, not full DAV conformance.
use crate::{request::ResourceTarget, Condition};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    InvalidCondition,
}

fn prefix(target: &ResourceTarget) -> String {
    format!(
        "\"gc1:{}:{}:{}:",
        target.scope().account(),
        target.scope().collection(),
        target.href()
    )
}

pub fn etag(target: &ResourceTarget, revision: u64) -> Result<String, Error> {
    if revision == 0 {
        return Err(Error::InvalidCondition);
    }
    Ok(format!("{}{revision}\"", prefix(target)))
}

/// Accept exactly one create precondition or one exact strong revision tag.
/// Header instances must be supplied separately; duplicate/list/weak/wildcard
/// match conditions are rejected in this intentionally limited profile.
/// Identity and ACL checks and atomic storage enforcement are external.
pub fn put_condition(
    target: &ResourceTarget,
    if_match: &[&str],
    if_none_match: &[&str],
) -> Result<Condition, Error> {
    match (if_match, if_none_match) {
        ([], ["*"]) => Ok(Condition::Create),
        ([tag], []) => parse_match(target, tag).map(Condition::Match),
        _ => Err(Error::InvalidCondition),
    }
}

pub fn delete_condition(
    target: &ResourceTarget,
    if_match: &[&str],
    if_none_match: &[&str],
) -> Result<u64, Error> {
    match (if_match, if_none_match) {
        ([tag], []) => parse_match(target, tag),
        _ => Err(Error::InvalidCondition),
    }
}

fn parse_match(target: &ResourceTarget, tag: &str) -> Result<u64, Error> {
    if tag.len() > 420 {
        return Err(Error::InvalidCondition);
    }
    let prefix = prefix(target);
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
        let create = put_condition(&target, &[], &["*"]).unwrap();
        let rev = store
            .put(target.scope(), target.href(), "uid", b"fixture", create)
            .unwrap();
        let tag = etag(&target, rev).unwrap();
        let update = put_condition(&target, &[&tag], &[]).unwrap();
        store
            .put(target.scope(), target.href(), "uid", b"changed", update)
            .unwrap();
        let stale = delete_condition(&target, &[&tag], &[]).unwrap();
        assert_eq!(
            store.delete(target.scope(), target.href(), stale),
            Err(crate::Error::Precondition)
        );
        let other = parse_resource_target("alice", "/dav/alice/tasks/b.ics").unwrap();
        assert_eq!(
            put_condition(&other, &[&tag], &[]),
            Err(Error::InvalidCondition)
        );
    }

    #[test]
    fn unsupported_and_ambiguous_conditions_refused() {
        let target = parse_resource_target("alice", "/dav/alice/tasks/a").unwrap();
        let tag = etag(&target, u64::MAX).unwrap();
        assert_eq!(delete_condition(&target, &[&tag], &[]), Ok(u64::MAX));
        assert_eq!(etag(&target, 0), Err(Error::InvalidCondition));
        for value in [
            "*",
            "W/\"gc1:alice:tasks:a:1\"",
            "\"gc1:alice:tasks:a:01\"",
            "\"gc1:alice:tasks:a:0\"",
            "\"gc1:alice:tasks:a:18446744073709551616\"",
            "\"gc1:alice:other:a:1\"",
            "\"gc1:alice:tasks:a:1\", \"other\"",
        ] {
            assert_eq!(
                put_condition(&target, &[value], &[]),
                Err(Error::InvalidCondition)
            );
        }
        assert!(put_condition(&target, &[], &[]).is_err());
        assert!(put_condition(&target, &[&tag, &tag], &[]).is_err());
        assert!(put_condition(&target, &[&tag], &["*"]).is_err());
        assert!(delete_condition(&target, &[], &["*"]).is_err());
    }
}
