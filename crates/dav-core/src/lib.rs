// SPDX-License-Identifier: AGPL-3.0-or-later
//! Synthetic, in-process resource model. Not an HTTP server or authentication boundary.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, VecDeque};

pub mod conditions;
pub mod request;

const MAX_PAYLOAD: usize = 1024 * 1024;
const MAX_ID: usize = 128;
const MAX_COLLECTIONS: usize = 32;
const MAX_RESOURCES: usize = 256;
const MAX_CHANGES: usize = 1024;
const MAX_BYTES: usize = 16 * 1024 * 1024;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Calendar,
    AddressBook,
    Tasks,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    InvalidId,
    InvalidPayload,
    NotFound,
    Conflict,
    Precondition,
    Quota,
    InvalidCursor,
    ExpiredCursor,
    Exhausted,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Condition {
    Create,
    Match(u64),
}
/// Caller-supplied synthetic scope. A production gateway must authenticate and bind this.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct Scope {
    account: String,
    collection: String,
}
impl Scope {
    pub fn account(&self) -> &str {
        &self.account
    }
    pub fn collection(&self) -> &str {
        &self.collection
    }
    pub fn new(account: &str, collection: &str) -> Result<Self, Error> {
        check_id(account)?;
        check_id(collection)?;
        Ok(Self {
            account: account.into(),
            collection: collection.into(),
        })
    }
}
pub fn check_id(s: &str) -> Result<(), Error> {
    if s.is_empty()
        || s.len() > MAX_ID
        || s == "."
        || s == ".."
        || !s
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
    {
        return Err(Error::InvalidId);
    }
    Ok(())
}
pub fn check_uid(s: &str) -> Result<(), Error> {
    if s.is_empty() || s.len() > 512 || s.chars().any(char::is_control) {
        return Err(Error::InvalidId);
    }
    Ok(())
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Resource {
    pub uid: String,
    pub payload: Vec<u8>,
    pub revision: u64,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Change {
    pub href: String,
    pub revision: u64,
    pub deleted: bool,
}
/// Opaque in-memory cursor, not a serialized or signed DAV sync token.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Cursor {
    scope: Scope,
    epoch: u64,
    sequence: u64,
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
struct Collection {
    kind: Kind,
    sequence: u64,
    floor: u64,
    resources: BTreeMap<String, Resource>,
    changes: VecDeque<Change>,
}
/// Epoch is externally supplied. Reuse across restarts is prohibited by the future gateway.
pub struct Store {
    epoch: u64,
    collections: BTreeMap<Scope, Collection>,
    bytes: usize,
}
impl Store {
    pub fn new(epoch: u64) -> Result<Self, Error> {
        if epoch == 0 {
            return Err(Error::InvalidCursor);
        }
        Ok(Self {
            epoch,
            collections: BTreeMap::new(),
            bytes: 0,
        })
    }
    pub fn create_collection(&mut self, scope: &Scope, kind: Kind) -> Result<(), Error> {
        if self.collections.contains_key(scope) {
            return Err(Error::Conflict);
        }
        if self.collections.len() >= MAX_COLLECTIONS {
            return Err(Error::Quota);
        }
        self.collections.insert(
            scope.clone(),
            Collection {
                kind,
                sequence: 0,
                floor: 0,
                resources: BTreeMap::new(),
                changes: VecDeque::new(),
            },
        );
        Ok(())
    }
    pub fn kind(&self, scope: &Scope) -> Result<Kind, Error> {
        Ok(self.collections.get(scope).ok_or(Error::NotFound)?.kind)
    }
    pub fn get(&self, scope: &Scope, href: &str) -> Result<&Resource, Error> {
        check_id(href)?;
        self.collections
            .get(scope)
            .and_then(|c| c.resources.get(href))
            .ok_or(Error::NotFound)
    }
    /// Store a bounded opaque payload. UID/format validation by protocol adapters is not implemented.
    pub fn put(
        &mut self,
        scope: &Scope,
        href: &str,
        uid: &str,
        payload: &[u8],
        condition: Condition,
    ) -> Result<u64, Error> {
        check_id(href)?;
        check_uid(uid)?;
        if payload.is_empty() || payload.len() > MAX_PAYLOAD {
            return Err(Error::InvalidPayload);
        }
        let c = self.collections.get_mut(scope).ok_or(Error::NotFound)?;
        let existing = c.resources.get(href);
        match (condition, existing) {
            (Condition::Create, None) => (),
            (Condition::Match(revision), Some(r)) if revision == r.revision => (),
            _ => return Err(Error::Precondition),
        }
        if existing.is_some_and(|r| r.uid != uid)
            || c.resources.iter().any(|(h, r)| h != href && r.uid == uid)
        {
            return Err(Error::Conflict);
        }
        if existing.is_none() && c.resources.len() >= MAX_RESOURCES {
            return Err(Error::Quota);
        }
        let old_len = existing.map_or(0, |r| r.payload.len());
        let new_total = self.bytes - old_len + payload.len();
        if new_total > MAX_BYTES {
            return Err(Error::Quota);
        }
        let rev = c.sequence.checked_add(1).ok_or(Error::Exhausted)?;
        c.resources.insert(
            href.into(),
            Resource {
                uid: uid.into(),
                payload: payload.to_vec(),
                revision: rev,
            },
        );
        self.bytes = new_total;
        record(
            c,
            Change {
                href: href.into(),
                revision: rev,
                deleted: false,
            },
        );
        Ok(rev)
    }
    pub fn delete(&mut self, scope: &Scope, href: &str, expected: u64) -> Result<u64, Error> {
        check_id(href)?;
        let c = self.collections.get_mut(scope).ok_or(Error::NotFound)?;
        let r = c.resources.get(href).ok_or(Error::NotFound)?;
        if r.revision != expected {
            return Err(Error::Precondition);
        }
        let rev = c.sequence.checked_add(1).ok_or(Error::Exhausted)?;
        self.bytes -= r.payload.len();
        c.resources.remove(href);
        record(
            c,
            Change {
                href: href.into(),
                revision: rev,
                deleted: true,
            },
        );
        Ok(rev)
    }
    pub fn snapshot(&self, scope: &Scope) -> Result<Snapshot, Error> {
        let c = self.collections.get(scope).ok_or(Error::NotFound)?;
        Ok(Snapshot {
            resources: c
                .resources
                .iter()
                .map(|(h, r)| (h.clone(), r.clone()))
                .collect(),
            cursor: Cursor {
                scope: scope.clone(),
                epoch: self.epoch,
                sequence: c.sequence,
            },
        })
    }
    pub fn changes(&self, scope: &Scope, cursor: &Cursor) -> Result<Delta, Error> {
        if &cursor.scope != scope || cursor.epoch != self.epoch {
            return Err(Error::InvalidCursor);
        }
        let c = self.collections.get(scope).ok_or(Error::NotFound)?;
        if cursor.sequence > c.sequence {
            return Err(Error::InvalidCursor);
        }
        if cursor.sequence < c.floor {
            return Err(Error::ExpiredCursor);
        }
        Ok(Delta {
            changes: c
                .changes
                .iter()
                .filter(|r| r.revision > cursor.sequence)
                .cloned()
                .collect(),
            cursor: Cursor {
                scope: scope.clone(),
                epoch: self.epoch,
                sequence: c.sequence,
            },
        })
    }
}
fn record(c: &mut Collection, change: Change) {
    c.sequence = change.revision;
    c.changes.push_back(change);
    if c.changes.len() > MAX_CHANGES {
        if let Some(old) = c.changes.pop_front() {
            c.floor = old.revision;
        }
    }
}
