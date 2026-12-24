# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic revision restoration planning; never applies remote writes."""
from dataclasses import dataclass
from hashlib import sha256
from .snapshots import _identifier, Snapshot
from .recovery import RecoveryJournal

@dataclass(frozen=True)
class RestorePlan:
    account: str
    collection: str
    generation: str
    resource: str
    expected_current: str | None
    target_revision: str
    payload_digest: str
    payload_size: int

def plan_restore(journal: RecoveryJournal, current_document: dict,
                 resource: str, target_revision: str) -> RestorePlan:
    """Return a preview bound to the current scoped snapshot and prior payload.
    Snapshot authenticity is a caller requirement; no live adapter exists.
    """
    current = Snapshot.parse(current_document)
    resource = _identifier(resource)
    target_revision = _identifier(target_revision)
    payload = journal.recover(current.account, current.collection, resource,
                              target_revision)
    return RestorePlan(current.account, current.collection, current.generation,
                       resource, current.resources.get(resource), target_revision,
                       sha256(payload).hexdigest(), len(payload))

def verify_restore(journal: RecoveryJournal, plan: RestorePlan,
                   current_document: dict) -> bytes:
    """Recover bytes only if the complete plan remains current. No mutation."""
    if not isinstance(plan, RestorePlan):
        raise ValueError("invalid restore plan")
    rebuilt = plan_restore(journal, current_document, plan.resource,
                           plan.target_revision)
    if rebuilt != plan:
        raise ValueError("restore preview is stale or invalid")
    return journal.recover(plan.account, plan.collection, plan.resource,
                           plan.target_revision)
