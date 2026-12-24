# SPDX-License-Identifier: GPL-3.0-or-later
"""Original isolated DAV policy preview. No network or storage writes."""
from dataclasses import dataclass
from typing import Mapping
from .identifiers import validate_identifier

@dataclass(frozen=True)
class Change:
    resource: str
    action: str
    base: str | None
    local: str | None
    remote: str | None

@dataclass(frozen=True)
class Preview:
    changes: tuple[Change, ...]
    blocked: bool
    reason: str | None

def preview(base: Mapping[str, str], local: Mapping[str, str],
            remote: Mapping[str, str], *, max_deletions: int = 10) -> Preview:
    """Compare complete snapshots of one already-authorized collection.
    Values are opaque revision identifiers, not personal resource contents.
    A missing key is a deletion only for complete, validated snapshots.
    Conflicts retain all three revision identifiers. This never applies writes.
    """
    if type(max_deletions) is not int or max_deletions < 0:
        raise ValueError("invalid deletion limit")
    for snapshot in (base, local, remote):
        for key, value in snapshot.items():
            validate_identifier(key)
            validate_identifier(value)
    changes=[]
    for key in sorted(base.keys() | local.keys() | remote.keys()):
        b,l,r=base.get(key),local.get(key),remote.get(key)
        if l==r:
            continue
        if l!=b and r!=b:
            action="conflict"
        elif l!=b:
            action="delete_remote" if l is None else ("create_remote" if r is None else "update_remote")
        else:
            action="delete_local" if r is None else ("create_local" if l is None else "update_local")
        changes.append(Change(key,action,b,l,r))
    deletions=sum(c.action.startswith("delete_") for c in changes)
    reason=("deletion_limit" if deletions>max_deletions else
            "unresolved_conflict" if any(c.action=="conflict" for c in changes) else None)
    return Preview(tuple(changes),reason is not None,reason)
