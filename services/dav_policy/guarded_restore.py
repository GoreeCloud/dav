# SPDX-License-Identifier: GPL-3.0-or-later
"""Put one synthetic item back to a preserved version, or bring it back.

The only code in this package that writes to a DAV collection. It accepts
only the trusted in-process fixture transport and one item at a time.
collection_restore uses it for whole collections. The only thing it can
remove is an item that DAV itself brought back, to undo that.

Two cases, with one order of work:
 - an item that exists now returns to an earlier version;
 - an item that the server says is gone is created again.

 1. the policy allows this actor and device to both recover and write;
 2. a fresh look at the collection still matches the reviewed preview;
 3. the collection as it is now is stored in the encrypted journal;
 4. a lasting note says which item is about to be written;
 5. the policy still allows the write;
 6. a PUT that the server refuses if the item changed (If-Match) or exists
    again (If-None-Match);
 7. a new read decides the outcome, which closes the note. The PUT response
    alone never does.

If the program stops after step 4, or the item cannot be read in step 7, the
note stays open. settle_attempt reads the item again and closes it.

Limits: actor, device and time come from the trusted caller. A revocation
that lands between steps 5 and 6 does not stop that one write.
"""
from dataclasses import dataclass
from hashlib import sha256

from . import restore_attempts
from .dav_observation import Observation, _ETAG, _NAME, _scope, capture_observed
from .observation_history import _validate, record_observation, verify_observation_receipt
from .observed_restore import ObservedRestorePreview, revalidate_observed_restore
from .policy_gate import FixturePolicyGate
from .recovery import MAX_PAYLOAD

_TYPES = {".ics": "text/calendar", ".vcf": "text/vcard"}
_ABSENT = "absent"


@dataclass(frozen=True)
class DeletedRestorePreview:
    account: str
    collection: str
    resource: str
    receipt_id: str
    observed_generation: str
    target_revision: str
    target_size: int


@dataclass(frozen=True)
class RestoreResult:
    status: str
    reason: str
    write_sent: bool = False
    # Receipt of the collection before the write. For an item that existed,
    # restoring from it is the undo.
    safety_receipt_id: str | None = None
    attempt_id: str | None = None
    # True when the outcome is not known yet. Use settle_attempt.
    attempt_open: bool = False


def _refused(reason):
    return RestoreResult("refused", reason)


def _state(request, path):
    """Return the verified ETag, _ABSENT, or None when neither is certain."""
    try:
        headers, body = request("GET", path, expected=200)
    except Exception:
        try:
            request("GET", path, expected=404)
        except Exception:
            return None
        return _ABSENT
    try:
        etag, raw = headers.get("ETag"), body.encode("utf-8")
    except Exception:
        return None
    if (type(etag) is not str or not _ETAG.fullmatch(etag) or len(raw) > MAX_PAYLOAD
            or '"' + sha256(raw).hexdigest() + '"' != etag):
        return None
    return etag


def preview_deleted_restore(journal, request, current: Observation, *, account,
                            collection, resource, receipt_id):
    """Preview the return of an item that the server itself says is gone.

    A listing that leaves an item out proves nothing, because the server can
    skip items that it cannot read. Only a 404 for the item counts.
    """
    if type(resource) is not str or not _NAME.fullmatch(resource):
        raise ValueError("invalid fixture resource")
    _validate(journal, current, account, collection)
    receipt = verify_observation_receipt(
        journal, account=account, collection=collection, receipt_id=receipt_id)
    target = next((r for r in receipt["resources"] if r["resource"] == resource), None)
    if target is None:
        raise ValueError("resource not in historical receipt")
    if (any(r.resource == resource for r in current.revisions)
            or _state(request, _scope(account, collection) + resource) != _ABSENT):
        raise ValueError("resource not confirmed as deleted")
    return DeletedRestorePreview(account, collection, resource, receipt_id,
                                 current.generation, target["revision"], target["size"])


def apply_observed_restore(gate, request, preview, *, policy_revision, actor, device, now, run_id=None):
    """Return an existing item to the previewed version. See _apply."""
    if type(preview) is not ObservedRestorePreview:
        raise ValueError("invalid fixture restore request")

    def recheck(journal, current):
        return revalidate_observed_restore(journal, preview, current).status == "already_current"
    return _apply(gate, request, preview, policy_revision, actor, device, now, recheck,
                  before=preview.expected_current, expected=204, run_id=run_id,
                  condition={"HTTP_IF_MATCH": preview.expected_current})


def apply_deleted_restore(gate, request, preview, *, policy_revision, actor, device, now, run_id=None):
    """Create a deleted item again in the previewed version. See _apply."""
    if type(preview) is not DeletedRestorePreview:
        raise ValueError("invalid fixture restore request")

    def recheck(journal, current):
        if preview_deleted_restore(
                journal, request, current, account=preview.account,
                collection=preview.collection, resource=preview.resource,
                receipt_id=preview.receipt_id) != preview:
            raise ValueError("stale or invalid fixture preview")
        return False
    return _apply(gate, request, preview, policy_revision, actor, device, now, recheck,
                  before=_ABSENT, expected=201, run_id=run_id,
                  condition={"HTTP_IF_NONE_MATCH": "*"})


def _apply(gate, request, preview, policy_revision, actor, device, now, recheck, *,
           before, expected, condition, run_id):
    """Apply one reviewed preview. Results carry no item contents.

    status is "restored", "already_current", "refused", "not_applied" or
    "unconfirmed". After "unconfirmed" the caller must look at the item
    before trying again; nothing here retries a write by itself.
    """
    if not isinstance(gate, FixturePolicyGate):
        raise ValueError("invalid fixture restore request")
    mime = _TYPES.get(preview.resource[-4:]) if type(preview.resource) is str else None
    if mime is None:
        return _refused("unsupported_resource_type")
    journal = gate._store.journal
    who = dict(account=preview.account, collection=preview.collection,
               actor=actor, device=device, now=now)

    decision = gate.authorize(revision=policy_revision, action="write", **who)
    if not decision.allowed:
        return _refused(decision.reason)
    decision, payload = gate.recover_revision(
        policy_revision=policy_revision, resource=preview.resource,
        resource_revision=preview.target_revision, **who)
    if not decision.allowed:
        return _refused(decision.reason)
    if '"' + sha256(payload).hexdigest() + '"' != preview.target_revision:
        return _refused("revision_unavailable")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return _refused("revision_unavailable")

    try:
        path = _scope(preview.account, preview.collection) + preview.resource
        current = capture_observed(request, account=preview.account,
                                   collection=preview.collection)
        already_current = recheck(journal, current)
    except Exception:
        # Includes a changed collection, an altered preview and a missing receipt.
        return _refused("preview_no_longer_valid")
    if already_current:
        return RestoreResult("already_current", "no_write_needed")

    try:
        safety = record_observation(journal, current, account=preview.account,
                                    collection=preview.collection)
        if before != _ABSENT:
            kept = journal.recover(preview.account, preview.collection, preview.resource, before)
            if '"' + sha256(kept).hexdigest() + '"' != before:
                raise ValueError("current version not preserved")
    except Exception:
        return _refused("current_version_not_preserved")

    try:
        attempt = restore_attempts.start(
            journal, account=preview.account, collection=preview.collection,
            resource=preview.resource, before=before, target_revision=preview.target_revision,
            safety_receipt_id=safety, started_at=now, run_id=run_id)
    except restore_attempts.UnsettledAttempt:
        return RestoreResult("refused", "earlier_attempt_unsettled", False, safety)
    except Exception:
        return RestoreResult("refused", "attempt_not_recorded", False, safety)

    decision = gate.authorize(revision=policy_revision, action="write", **who)
    if not decision.allowed:
        still_open = not _finish(journal, attempt, "not_sent")
        return RestoreResult("refused", decision.reason, False, safety, attempt.attempt_id, still_open)

    try:
        request("PUT", path, text, expected=expected, mime=mime, **condition)
    except Exception:
        # Refused, failed or answered with an error after it was applied.
        # The read below tells which; the error text may hold private data.
        pass
    status, reason, still_open = _settle(journal, request, attempt)
    return RestoreResult(status, reason, True, safety, attempt.attempt_id, still_open)


def remove_restored(gate, request, *, account, collection, resource, revision,
                    policy_revision, actor, device, now, run_id):
    """Remove an item that a run brought back, only while it is unchanged.

    Needs the delete and recover permissions. The removed version stays in
    the history, so this can be undone as well.
    """
    if not isinstance(gate, FixturePolicyGate) or type(resource) is not str or not _NAME.fullmatch(resource):
        raise ValueError("invalid fixture removal request")
    journal = gate._store.journal
    who = dict(account=account, collection=collection, actor=actor, device=device, now=now)
    decision = gate.authorize(revision=policy_revision, action="delete", **who)
    if not decision.allowed:
        return _refused(decision.reason)
    decision, _ = gate.recover_revision(policy_revision=policy_revision, resource=resource,
                                        resource_revision=revision, **who)
    if not decision.allowed:
        return _refused(decision.reason)
    try:
        path = _scope(account, collection) + resource
        current = capture_observed(request, account=account, collection=collection)
        if not any(r.resource == resource and r.revision == revision for r in current.revisions):
            return _refused("preview_no_longer_valid")
        safety = record_observation(journal, current, account=account, collection=collection)
    except Exception:
        return _refused("current_version_not_preserved")
    try:
        attempt = restore_attempts.start(
            journal, account=account, collection=collection, resource=resource, before=revision,
            target_revision=_ABSENT, safety_receipt_id=safety, started_at=now, run_id=run_id)
    except restore_attempts.UnsettledAttempt:
        return RestoreResult("refused", "earlier_attempt_unsettled", False, safety)
    except Exception:
        return RestoreResult("refused", "attempt_not_recorded", False, safety)
    decision = gate.authorize(revision=policy_revision, action="delete", **who)
    if not decision.allowed:
        still_open = not _finish(journal, attempt, "not_sent")
        return RestoreResult("refused", decision.reason, False, safety, attempt.attempt_id, still_open)
    try:
        request("DELETE", path, expected=200, HTTP_IF_MATCH=revision)
    except Exception:
        pass  # As in _apply: the read below decides.
    status, reason, still_open = _settle(journal, request, attempt)
    return RestoreResult(status, reason, True, safety, attempt.attempt_id, still_open)


def _finish(journal, attempt, outcome):
    """Close the note. When that fails it stays open, which is the safe side."""
    try:
        restore_attempts.finish(journal, attempt, outcome)
    except Exception:
        return False
    return True


def _settle(journal, request, attempt):
    """Read the item and close the note. Never writes to the collection."""
    found = _state(request, _scope(attempt.account, attempt.collection) + attempt.resource)
    if found is None:
        return "unconfirmed", "resource_unreadable", True
    outcome, status, reason = (
        ("restored", "restored", "verified_by_read") if found == attempt.target_revision else
        ("not_applied", "not_applied", "resource_unchanged") if found == attempt.before else
        ("differs", "unconfirmed", "resource_differs"))
    return status, reason, not _finish(journal, attempt, outcome)


def settle_attempt(gate, request, attempt, *, policy_revision, actor, device, now):
    """Find out how an open attempt ended, for example after a crash.

    Needs the recover permission. The collection is only read. "unconfirmed"
    with attempt_open=False means that the item now holds something else, such
    as an edit from another device, and that a person should look at it.

    An interrupted run is closed as "stopped" once its items are settled. What
    it did can then be undone, or the rest restored with a new preview.
    """
    if not isinstance(gate, FixturePolicyGate) or type(attempt) is not restore_attempts.Attempt:
        raise ValueError("invalid fixture attempt")
    decision = gate.authorize(account=attempt.account, collection=attempt.collection,
                              revision=policy_revision, actor=actor, device=device,
                              action="recover", now=now)
    if not decision.allowed:
        return RestoreResult("refused", decision.reason, attempt_id=attempt.attempt_id, attempt_open=True)
    journal = gate._store.journal
    still_open = restore_attempts.open_attempts(
        journal, account=attempt.account, collection=attempt.collection)
    if attempt not in still_open:
        raise ValueError("fixture attempt is not open")
    if attempt.resource == restore_attempts.RUN:
        if any(a.run_id == attempt.attempt_id for a in still_open):
            return RestoreResult("refused", "earlier_attempt_unsettled", False,
                                 attempt.safety_receipt_id, attempt.attempt_id, True)
        return RestoreResult("stopped", "run_interrupted", False, attempt.safety_receipt_id,
                             attempt.attempt_id, not _finish(journal, attempt, "stopped"))
    status, reason, still_open = _settle(journal, request, attempt)
    return RestoreResult(status, reason, False, attempt.safety_receipt_id, attempt.attempt_id, still_open)
