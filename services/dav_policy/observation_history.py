# SPDX-License-Identifier: GPL-3.0-or-later
"""Preserve observed synthetic DAV revisions without inferring completeness.

Trusted local fixture operators only. This is not an authenticated capture
service, a complete collection backup, or an authorization to modify DAV data.
"""
from contextlib import closing
from dataclasses import dataclass
import json
from hashlib import sha256

from .dav_observation import Observation, _scope, _NAME, _ETAG
from .encrypted_recovery import FixturePayloadCodec
from .recovery import RecoveryJournal, Revision, MAX_COLLECTION_BYTES, MAX_ITEMS, MAX_PAYLOAD


@dataclass(frozen=True)
class PreservationResult:
    observed_count: int
    payload_bytes: int
    complete: bool = False


def preserve_observed(journal: RecoveryJournal, observation: Observation, *,
                      account: str, collection: str) -> PreservationResult:
    """Validate one observation and append its revisions atomically.

    Repeated identical revisions are idempotent. No completeness assertion,
    deletion, restoration or remote write is performed. The returned counts
    describe the observation, not the number of newly inserted rows.
    """
    result = _validate(journal, observation, account, collection)
    if observation.revisions:
        journal._record(account, collection, observation.revisions,
                        max_items=MAX_ITEMS, max_bytes=MAX_COLLECTION_BYTES)
    return result


def _validate(journal, observation, account, collection):
    _scope(account, collection)
    if not isinstance(journal, RecoveryJournal) or not isinstance(journal.codec, FixturePayloadCodec):
        raise ValueError("encrypted fixture journal required")
    if (type(observation) is not Observation
            or (observation.account, observation.collection) != (account, collection)
            or type(observation.generation) is not str
            or not _ETAG.fullmatch(observation.generation)
            or type(observation.revisions) is not tuple
            or len(observation.revisions) > MAX_ITEMS):
        raise ValueError("invalid fixture observation")
    seen = set()
    total = 0
    for revision in observation.revisions:
        if (type(revision) is not Revision
                or type(revision.resource) is not str
                or not _NAME.fullmatch(revision.resource)
                or revision.resource in seen
                or type(revision.revision) is not str
                or not _ETAG.fullmatch(revision.revision)
                or type(revision.payload) is not bytes
                or len(revision.payload) > MAX_PAYLOAD
                or '"' + sha256(revision.payload).hexdigest() + '"' != revision.revision):
            raise ValueError("invalid observed revision")
        seen.add(revision.resource)
        total += len(revision.payload)
        if total > MAX_COLLECTION_BYTES:
            raise ValueError("observed revision batch exceeds bounds")
    return PreservationResult(len(seen), total)

def _receipt(observation, result):
    return json.dumps({
        "version": 1, "kind": "synthetic_observation_receipt",
        "account": observation.account, "collection": observation.collection,
        "generation": observation.generation, "complete": False,
        "observed_count": result.observed_count, "payload_bytes": result.payload_bytes,
        "resources": [{"resource": r.resource, "revision": r.revision, "size": len(r.payload)}
                      for r in sorted(observation.revisions, key=lambda r:r.resource)]
    }, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def record_observation(journal, observation, *, account, collection):
    """Atomically retain observed revisions and their immutable receipt ID."""
    result = _validate(journal, observation, account, collection)
    payload = _receipt(observation, result)
    receipt_id = sha256(payload).hexdigest()
    journal._record(account, collection, observation.revisions,
                    observation_receipt=(receipt_id, payload),
                    max_items=MAX_ITEMS, max_bytes=MAX_COLLECTION_BYTES)
    return receipt_id


def verify_observation_receipt(journal, *, account, collection, receipt_id):
    """Return verified metadata only, checking all referenced bytes in one snapshot.

    This trusted fixture operation establishes local integrity, not producer
    authenticity, capture time, completeness or restoration authorization.
    """
    _scope(account, collection)
    if (not isinstance(journal, RecoveryJournal)
            or not isinstance(journal.codec, FixturePayloadCodec)
            or type(receipt_id) is not str or len(receipt_id) != 64
            or any(c not in "0123456789abcdef" for c in receipt_id)):
        raise ValueError("invalid fixture receipt request")
    with closing(journal._connect()) as db:
        db.execute("BEGIN")
        raw = journal._observation_receipt_in(db, account, collection, receipt_id)
        try:
            doc = json.loads(raw)
            rows = doc["resources"]
            if type(rows) is not list or len(rows) > MAX_ITEMS:
                raise ValueError("invalid fixture receipt")
            revisions = []
            total = 0
            for row in rows:
                name, version = row["resource"], row["revision"]
                if (type(name) is not str or not _NAME.fullmatch(name)
                        or type(version) is not str or not _ETAG.fullmatch(version)):
                    raise ValueError("invalid fixture receipt")
                data = journal._recover_in(db, account, collection, name, version)
                total += len(data)
                if len(data) > MAX_PAYLOAD or total > MAX_COLLECTION_BYTES:
                    raise ValueError("invalid fixture receipt")
                revisions.append(Revision(name, version, data))
            observation = Observation(account, collection, doc["generation"], tuple(revisions))
            result = _validate(journal, observation, account, collection)
            if _receipt(observation, result) != raw:
                raise ValueError("invalid fixture receipt")
        except (TypeError, IndexError, UnicodeError, RecursionError) as exc:
            raise ValueError("invalid fixture receipt") from exc
        return doc
