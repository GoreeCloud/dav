// SPDX-License-Identifier: AGPL-3.0-or-later
//! Synthetic request-target boundary. Not a DAV HTTP server or authentication.
use crate::{check_id, Scope};

const MAX_TARGET_BYTES: usize = 400;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    InvalidTarget,
    ScopeDenied,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ResourceTarget {
    scope: Scope,
    href: String,
}

impl ResourceTarget {
    pub fn scope(&self) -> &Scope {
        &self.scope
    }
    pub fn href(&self) -> &str {
        &self.href
    }
}

/// Strict development profile: /dav/ACCOUNT/COLLECTION/RESOURCE.
/// Only raw, undecoded ASCII targets are accepted. No escapes, normalization,
/// query, fragment, trailing slash or absolute URI. The account argument
/// must come from an independently authenticated authority in a future
/// gateway; this function does not establish collection-level permission.
pub fn parse_resource_target(account: &str, target: &str) -> Result<ResourceTarget, Error> {
    check_id(account).map_err(|_| Error::ScopeDenied)?;
    if target.len() > MAX_TARGET_BYTES {
        return Err(Error::InvalidTarget);
    }
    let mut parts = target.split('/');
    if parts.next() != Some("") || parts.next() != Some("dav") {
        return Err(Error::InvalidTarget);
    }
    let owner = parts.next().ok_or(Error::InvalidTarget)?;
    let collection = parts.next().ok_or(Error::InvalidTarget)?;
    let href = parts.next().ok_or(Error::InvalidTarget)?;
    if parts.next().is_some() {
        return Err(Error::InvalidTarget);
    }
    let scope = Scope::new(owner, collection).map_err(|_| Error::InvalidTarget)?;
    check_id(href).map_err(|_| Error::InvalidTarget)?;
    if owner != account {
        return Err(Error::ScopeDenied);
    }
    Ok(ResourceTarget {
        scope,
        href: href.to_owned(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_route_and_case() {
        let target = parse_resource_target("Alice", "/dav/Alice/calendar/event.ics").unwrap();
        assert_eq!(target.scope().account(), "Alice");
        assert_eq!(target.scope().collection(), "calendar");
        assert_eq!(target.href(), "event.ics");
        assert_eq!(
            parse_resource_target("alice", "/dav/Alice/calendar/event.ics"),
            Err(Error::ScopeDenied)
        );
    }

    #[test]
    fn no_cross_account_or_invalid_authority() {
        assert_eq!(
            parse_resource_target("alice", "/dav/bob/tasks/task.ics"),
            Err(Error::ScopeDenied)
        );
        assert_eq!(
            parse_resource_target("", "/dav/alice/tasks/task.ics"),
            Err(Error::ScopeDenied)
        );
    }

    #[test]
    fn refuses_ambiguous_targets() {
        for target in [
            "/dav/alice/tasks/../a",
            "/dav/alice/tasks/.",
            "/dav/alice/tasks/%2e%2e",
            "/dav/alice/tasks/a%2fb",
            "/dav/alice/tasks/a?x",
            "/dav/alice/tasks/a#x",
            "/dav/alice/tasks/a\\b",
            "/dav/alice/tasks/a/",
            "/dav//tasks/a",
            "/dav/alice//a",
            "/dav/alice/tasks/",
            "//dav/alice/tasks/a",
            "https://example.invalid/dav/alice/tasks/a",
            "/DAV/alice/tasks/a",
            "/dav/alice/tasks/é",
            "/dav/alice/tasks/a\n",
        ] {
            assert_eq!(
                parse_resource_target("alice", target),
                Err(Error::InvalidTarget)
            );
        }
    }

    #[test]
    fn exact_component_limits() {
        let account = "a".repeat(128);
        let collection = "b".repeat(128);
        let href = "c".repeat(128);
        assert!(parse_resource_target(
            &account,
            &format!("/dav/{account}/{collection}/{href}")
        )
        .is_ok());
        assert_eq!(
            parse_resource_target(&account, &format!("/dav/{account}/{collection}/{href}x")),
            Err(Error::InvalidTarget)
        );
    }
}
