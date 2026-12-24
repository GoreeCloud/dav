# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic, immutable conflict decisions. No live writes or identity claims."""
import json
from hashlib import sha256
from .conflicts import load_conflict_receipt
from .encrypted_recovery import FixturePayloadCodec
from .snapshots import Snapshot, _identifier

def _prepare(journal, account, collection, receipt_id, resource, choice, current):
    if not isinstance(journal.codec, FixturePayloadCodec):
        raise ValueError("encrypted fixture journal required")
    resource=_identifier(resource)
    if choice not in ("base","local","remote"):
        raise ValueError("unsupported conflict choice")
    receipt=load_conflict_receipt(journal,account,collection,receipt_id)
    if not isinstance(current,dict) or set(current)!={"local","remote"}:
        raise ValueError("both current snapshots required")
    snapshots=[Snapshot.parse(current[k]) for k in ("local","remote")]
    if any((s.account,s.collection)!=(account,collection) for s in snapshots):
        raise ValueError("snapshot scope mismatch")
    if [s.generation for s in snapshots]!=receipt["generations"][1:]:
        raise ValueError("stale conflict generations")
    matches=[c for c in receipt["conflicts"] if c["resource"]==resource]
    if len(matches)!=1:
        raise ValueError("unknown conflict resource")
    conflict=matches[0]
    for name,snapshot in zip(("local","remote"),snapshots):
        if snapshot.resources.get(resource)!=conflict[name]:
            raise ValueError("stale conflict revision")
    revision=conflict[choice]
    if revision is None:
        raise ValueError("deletion decisions are not supported")
    payload=journal.recover(account,collection,resource,revision)
    return {"version":1,"receipt_id":receipt_id,"resource":resource,
            "choice":choice,"revision":revision,"generations":receipt["generations"],
            "payload_sha256":sha256(payload).hexdigest(),"payload_size":len(payload),
            "status":"recorded_not_applied"}

def record_decision(journal, account, collection, receipt_id, resource, choice, current):
    """Record a fixture choice only, not approval or synchronization."""
    decision=_prepare(journal,account,collection,receipt_id,resource,choice,current)
    encoded=json.dumps(decision,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode("ascii")
    journal._record_decision(account,collection,receipt_id,resource,encoded)
    return decision

def load_decision(journal,account,collection,receipt_id,resource):
    if not isinstance(journal.codec, FixturePayloadCodec):
        raise ValueError("encrypted fixture journal required")
    return json.loads(journal.recover_decision(account,collection,receipt_id,resource))

def revalidate_decision(journal,account,collection,receipt_id,resource,current):
    recorded=load_decision(journal,account,collection,receipt_id,resource)
    fresh=_prepare(journal,account,collection,receipt_id,resource,recorded["choice"],current)
    if fresh!=recorded:
        raise ValueError("stale or invalid conflict decision")
    return fresh
