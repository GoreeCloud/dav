# SPDX-License-Identifier: GPL-3.0-or-later
"""Put one synthetic item back to a preserved version, or bring it back.

The only code in this package that writes to a DAV collection. It accepts
only the trusted in-process fixture transport and one item at a time.
collection_restore uses it for whole collections. The only thing it can
remove is an item that DAV itself brought back, to undo that.

Every write goes through write_item, in this order:

 1. the policy allows this actor and device to do it;
 2. the answer comes through a write fence, and the item is still as the
    person saw it in the preview;
 3. the version that will be replaced is in the encrypted journal;
 4. a lasting note says which item is about to be written;
 5. the policy still allows the write;
 6. the write, which the server refuses if the item changed (If-Match) or
    exists again (If-None-Match), and which the fence lets through once;
 7. a new read decides the outcome, which closes the note. The answer to the
    write alone never does.

If the program stops after step 4, or the item cannot be read in step 7, the
note stays open. settle_attempt reads the item again and closes it. A closed
note is final: the fence refuses a write that arrives later.

Limits: actor, device and time come from the trusted caller. A revocation
that lands between steps 5 and 6 does not stop that one write.
"""
from dataclasses import dataclass
from hashlib import sha256

from . import restore_attempts, write_fence
from .dav_observation import Observation, _ETAG, _NAME, _scope, capture_observed
from .observation_history import _validate, record_observation, verify_observation_receipt
from .observed_restore import ObservedRestorePreview, revalidate_observed_restore
from .policy_gate import FixturePolicyGate
from .recovery import MAX_PAYLOAD
from .restore_attempts import ABSENT

_TYPES = {".ics": "text/calendar", ".vcf": "text/vcard"}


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


def _etag(raw):
    return '"' + sha256(raw).hexdigest() + '"'


def _read(request, path, **sent):
    """Return the verified ETag, ABSENT, or None when neither is certain, and the headers."""
    try:
        headers, body = request("GET", path, expected=200, **sent)
    except Exception:
        try:
            headers, _ = request("GET", path, expected=404, **sent)
        except Exception:
            return None, None
        return ABSENT, headers
    try:
        etag, raw = headers.get("ETag"), body.encode("utf-8")
    except Exception:
        return None, None
    if type(etag) is not str or not _ETAG.fullmatch(etag) or len(raw) > MAX_PAYLOAD or _etag(raw) != etag:
        return None, None
    return etag, headers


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
            or _read(request, _scope(account, collection) + resource)[0] != ABSENT):
        raise ValueError("resource not confirmed as deleted")
    return DeletedRestorePreview(account, collection, resource, receipt_id,
                                 current.generation, target["revision"], target["size"])


def apply_observed_restore(gate, request, preview, *, policy_revision, actor, device, now):
    """Return an existing item to the previewed version. See write_item."""
    if type(preview) is not ObservedRestorePreview:
        raise ValueError("invalid fixture restore request")

    def recheck(journal, current):
        return revalidate_observed_restore(journal, preview, current).status == "already_current"
    return _apply(gate, request, preview, preview.expected_current, recheck,
                  policy_revision=policy_revision, actor=actor, device=device, now=now)


def apply_deleted_restore(gate, request, preview, *, policy_revision, actor, device, now):
    """Create a deleted item again in the previewed version. See write_item."""
    if type(preview) is not DeletedRestorePreview:
        raise ValueError("invalid fixture restore request")

    def recheck(journal, current):
        if preview_deleted_restore(
                journal, request, current, account=preview.account,
                collection=preview.collection, resource=preview.resource,
                receipt_id=preview.receipt_id) != preview:
            raise ValueError("stale or invalid fixture preview")
        return False
    return _apply(gate, request, preview, ABSENT, recheck,
                  policy_revision=policy_revision, actor=actor, device=device, now=now)


def _apply(gate, request, preview, before, recheck, **who):
    """Check a reviewed preview against the whole collection, then write.

    status is "restored", "already_current", "refused", "not_applied" or
    "unconfirmed". After "unconfirmed" the caller must look at the item
    before trying again; nothing here retries a write by itself. Results
    carry no item contents.
    """
    if not isinstance(gate, FixturePolicyGate):
        raise ValueError("invalid fixture restore request")
    scope = dict(account=preview.account, collection=preview.collection)
    reason, _ = _permit(gate, preview.resource, preview.target_revision, **scope, **who)
    if reason:
        return _refused(reason)
    journal = gate._store.journal
    try:
        current = capture_observed(request, **scope)
        already_current = recheck(journal, current)
    except Exception:
        # Includes a changed collection, an altered preview and a missing receipt.
        return _refused("preview_no_longer_valid")
    if already_current:
        return RestoreResult("already_current", "no_write_needed")
    try:
        safety = record_observation(journal, current, **scope)
    except Exception:
        return _refused("current_version_not_preserved")
    return write_item(gate, request, resource=preview.resource, before=before,
                      target=preview.target_revision, safety_receipt_id=safety, **scope, **who)


def _permit(gate, resource, target, *, account, collection, policy_revision, actor, device, now):
    """Return why the write may not happen, or None and the text to write."""
    if type(resource) is not str or not _NAME.fullmatch(resource) or resource[-4:] not in _TYPES:
        return "unsupported_resource_type", None
    who = dict(account=account, collection=collection, actor=actor, device=device, now=now)
    decision = gate.authorize(revision=policy_revision, action=_action(target), **who)
    if not decision.allowed:
        return decision.reason, None
    if target == ABSENT:
        decision = gate.authorize(revision=policy_revision, action="recover", **who)
        return (None if decision.allowed else decision.reason), None
    decision, payload = gate.recover_revision(
        policy_revision=policy_revision, resource=resource, resource_revision=target, **who)
    if not decision.allowed:
        return decision.reason, None
    try:
        if _etag(payload) != target:
            raise ValueError("wrong revision")
        return None, payload.decode("utf-8")
    except ValueError:
        return "revision_unavailable", None


def _action(target):
    return "delete" if target == ABSENT else "write"


def write_item(gate, request, *, account, collection, resource, before, target,
               safety_receipt_id, policy_revision, actor, device, now, run_id=None):
    """Bring one item from one known version to another. See the module text.

    before and target are versions or ABSENT. Removing needs the delete
    permission, everything else the write permission, and both need recover.
    """
    if not isinstance(gate, FixturePolicyGate):
        raise ValueError("invalid fixture restore request")
    scope = dict(account=account, collection=collection)
    reason, text = _permit(gate, resource, target, policy_revision=policy_revision,
                           actor=actor, device=device, now=now, **scope)
    if reason:
        return RestoreResult("refused", reason, False, safety_receipt_id)
    journal = gate._store.journal
    path = _scope(account, collection) + resource
    found, headers = _read(request, path, **{write_fence.HEADER: write_fence.CHECK})
    if found is None:
        return RestoreResult("refused", "resource_unreadable", False, safety_receipt_id)
    if not write_fence.guards(journal, headers):
        return RestoreResult("refused", "no_write_fence", False, safety_receipt_id)
    if found != before:
        return RestoreResult("refused", "item_changed_after_preview", False, safety_receipt_id)
    try:
        if before != ABSENT and _etag(journal.recover(account, collection, resource, before)) != before:
            raise ValueError("wrong revision")
    except Exception:
        return RestoreResult("refused", "current_version_not_preserved", False, safety_receipt_id)
    try:
        attempt = restore_attempts.start(
            journal, resource=resource, before=before, target_revision=target,
            safety_receipt_id=safety_receipt_id, started_at=now, run_id=run_id, **scope)
    except restore_attempts.UnsettledAttempt:
        return RestoreResult("refused", "earlier_attempt_unsettled", False, safety_receipt_id)
    except Exception:
        return RestoreResult("refused", "attempt_not_recorded", False, safety_receipt_id)

    decision = gate.authorize(revision=policy_revision, actor=actor, device=device,
                              action=_action(target), now=now, **scope)
    if not decision.allowed:
        still_open = not _finish(journal, attempt, "not_sent")
        return RestoreResult("refused", decision.reason, False, safety_receipt_id,
                             attempt.attempt_id, still_open)
    headers = {write_fence.HEADER: attempt.attempt_id}
    headers |= {"HTTP_IF_NONE_MATCH": "*"} if before == ABSENT else {"HTTP_IF_MATCH": before}
    try:
        if target == ABSENT:
            request("DELETE", path, expected=200, **headers)
        else:
            request("PUT", path, text, expected=201 if before == ABSENT else 204,
                    mime=_TYPES[resource[-4:]], **headers)
    except Exception:
        # Refused, failed or answered with an error after it was applied.
        # _settle tells which; the error text may hold private data.
        pass
    status, reason, still_open = _settle(journal, request, attempt)
    return RestoreResult(status, reason, True, safety_receipt_id, attempt.attempt_id, still_open)


def _finish(journal, attempt, outcome):
    """Close the note. When that fails it stays open, which is the safe side."""
    try:
        restore_attempts.finish(journal, attempt, outcome)
    except Exception:
        return False
    return True


def _settle(journal, request, attempt):
    """Find out how the write ended and close the note. Never writes an item."""
    try:
        if restore_attempts.close_unadmitted(journal, attempt):
            # The write never came to the engine, and from now on it cannot.
            return "not_applied", "never_reached_the_server", False
        instance = restore_attempts.writing(journal, attempt)
    except Exception:
        return "unconfirmed", "note_unreadable", True
    if instance is not None and write_fence.is_alive(journal, instance):
        return "unconfirmed", "still_writing", True
    found, _ = _read(request, _scope(attempt.account, attempt.collection) + attempt.resource)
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
