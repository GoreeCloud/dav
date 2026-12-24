# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic conflict preservation; no synchronization writes.

The input snapshots and payload/revision correspondence must be supplied by a
trusted fixture producer. This does not authenticate a DAV server or caller.
"""
from dataclasses import dataclass, asdict
from hashlib import sha256
import json
from typing import Mapping

from . import Change, Preview
from .snapshots import Snapshot, preview_document
from .recovery import RecoveryJournal, Revision, MAX_BATCH
from .encrypted_recovery import FixturePayloadCodec

@dataclass(frozen=True)
class ConflictReceipt:
    account: str
    collection: str
    generations: tuple[str, str, str]
    conflicts: tuple[Change, ...]
    preserved_count: int
    preview: Preview
    receipt_id: str | None

def preserve_conflicts(journal: RecoveryJournal, document: dict,
                       payloads: Mapping[tuple[str, str], bytes],
                       *, max_deletions: int = 0) -> ConflictReceipt:
    """Atomically preserve every existing variant of each classified conflict.

    Missing variants denote deletion, not an empty payload. All requested
    payloads must be present; extraneous keys fail closed. The journal persists the conflict roles and payloads in a single transaction.
    """
    if not isinstance(journal.codec, FixturePayloadCodec):
        raise ValueError("encrypted fixture journal required")
    result = preview_document(document, max_deletions=max_deletions)
    snapshots = tuple(Snapshot.parse(document[k]) for k in ("base", "local", "remote"))
    scope = snapshots[0].account, snapshots[0].collection
    conflicts = tuple(change for change in result.changes if change.action == "conflict")
    required = set()
    for change in conflicts:
        for rev in (change.base, change.local, change.remote):
            if rev is not None:
                required.add((change.resource, rev))
                if len(required) > MAX_BATCH:
                    raise ValueError("conflict batch exceeds fixture limit")
    if len(payloads) != len(required) or set(payloads) != required:
        raise ValueError("conflict payload coverage mismatch")
    generations = tuple(s.generation for s in snapshots)
    receipt_id = None
    if required:
        record = {"version": 1, "account": scope[0], "collection": scope[1],
                  "generations": generations, "conflicts": [asdict(c) for c in conflicts],
                  "preserved_count": len(required), "blocked_reason": result.reason}
        encoded = json.dumps(record, sort_keys=True, ensure_ascii=True,
                             separators=(",", ":")).encode("ascii")
        receipt_id = sha256(encoded).hexdigest()
        journal._record(*scope, (Revision(resource, revision, payloads[(resource, revision)])
                                 for resource, revision in sorted(required)),
                        receipt=(receipt_id, encoded))
    return ConflictReceipt(*scope, generations, conflicts, len(required), result, receipt_id)

def load_conflict_receipt(journal: RecoveryJournal, account: str,
                          collection: str, receipt_id: str) -> dict:
    """Read authenticated stored fixture metadata; never resolve a conflict."""
    if not isinstance(journal.codec, FixturePayloadCodec):
        raise ValueError("encrypted fixture journal required")
    return json.loads(journal.recover_receipt(account, collection, receipt_id))
