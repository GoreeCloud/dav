# SPDX-License-Identifier: GPL-3.0-or-later
"""Return a whole synthetic collection to an earlier state, and undo that.

A preview lists every change before anything is written:
 - "change": the item goes back to its earlier version;
 - "bring_back": the server says that the item is gone, and it is created again;
 - "remove": only in an undo, an item that DAV itself brought back;
 - added items, which are newer than the earlier state, are listed and kept.

Items are written one after another with guarded_restore, so each has its own
checks and its own note. The first item that does not end as "restored" stops
the run. The result then says what is done, where it stopped, and what was
not started. Nothing is rolled back by itself: a person can undo the finished
part, or make a new preview for the rest.

Limits: at most 64 items and 8 MiB, like every observation. Other devices can
see the collection half restored while a run is going.
"""
from dataclasses import dataclass

from . import restore_attempts
from .dav_observation import _scope, capture_observed
from .guarded_restore import (
    _ABSENT, _TYPES, _finish, _state, apply_deleted_restore, apply_observed_restore,
    preview_deleted_restore, remove_restored)
from .observation_history import _validate, record_observation, verify_observation_receipt
from .observed_restore import preview_observed_restore
from .policy_gate import FixturePolicyGate


@dataclass(frozen=True)
class Step:
    action: str
    resource: str
    before: str
    target: str
    # Receipt that holds the target version. None for "remove".
    receipt_id: str | None


@dataclass(frozen=True)
class CollectionPreview:
    account: str
    collection: str
    observed_generation: str
    # The receipt to return to, or the run to undo.
    source: str
    undo: bool
    steps: tuple[Step, ...]
    unchanged: tuple[str, ...]
    # Items that are left as they are, and why.
    kept: tuple[tuple[str, str], ...]
    leave: tuple[str, ...]


@dataclass(frozen=True)
class CollectionResult:
    status: str
    reason: str
    done: tuple[str, ...] = ()
    stopped_at: str | None = None
    not_started: tuple[str, ...] = ()
    run_id: str | None = None
    safety_receipt_id: str | None = None
    # True when the run could not be closed. Use settle_attempt.
    run_open: bool = False


def _leave(names):
    names = tuple(sorted(set(names)))
    if any(type(n) is not str for n in names):
        raise ValueError("invalid fixture resource")
    return names


def _action(before, target):
    return "remove" if target == _ABSENT else "bring_back" if before == _ABSENT else "change"


def preview_collection_restore(journal, request, current, *, account, collection,
                               receipt_id, leave=()):
    """List every change that would return the collection to a receipt.

    An item that is missing from the list but not confirmed as deleted makes
    the preview fail. Name an item in leave to restore everything else.
    """
    leave = _leave(leave)
    _validate(journal, current, account, collection)
    receipt = verify_observation_receipt(journal, account=account, collection=collection, receipt_id=receipt_id)
    now = {r.resource: r.revision for r in current.revisions}
    then = {r["resource"]: r["revision"] for r in receipt["resources"]}
    steps, unchanged, kept = [], [], [(name, "added_later") for name in now.keys() - then.keys()]
    for name, target in then.items():
        if name in leave:
            kept.append((name, "left_on_request"))
        elif now.get(name) == target:
            unchanged.append(name)
        elif name[-4:] not in _TYPES:
            raise ValueError("unsupported resource type")
        else:
            before = now.get(name) or _state(request, _scope(account, collection) + name)
            if name not in now and before != _ABSENT:
                raise ValueError("resource not confirmed as deleted")
            steps.append(Step(_action(before, target), name, before, target, receipt_id))
    return _preview(account, collection, current, receipt_id, False, steps, unchanged, kept, leave)


def preview_collection_undo(journal, request, current, *, account, collection, run_id, leave=()):
    """List what would undo one run: only the items that the run restored.

    An item that changed after the run is kept as it is now.
    """
    leave = _leave(leave)
    _validate(journal, current, account, collection)
    now = {r.resource: r.revision for r in current.revisions}
    steps, kept = [], []
    for item, outcome in restore_attempts.run_items(
            journal, account=account, collection=collection, run_id=run_id):
        name = item.resource
        if outcome is None:
            raise ValueError("fixture run has an unsettled item")
        if outcome != "restored":
            continue
        found = now.get(name) or _state(request, _scope(account, collection) + name)
        if found is None:
            raise ValueError("resource cannot be read")
        if name in leave:
            kept.append((name, "left_on_request"))
        elif found != item.target_revision:
            kept.append((name, "changed_later"))
        else:
            action = _action(item.target_revision, item.before)
            steps.append(Step(action, name, item.target_revision, item.before,
                              None if action == "remove" else item.safety_receipt_id))
    return _preview(account, collection, current, run_id, True, steps, [], kept, leave)


def _preview(account, collection, current, source, undo, steps, unchanged, kept, leave):
    return CollectionPreview(account, collection, current.generation, source, undo,
                             tuple(sorted(steps, key=lambda s: s.resource)),
                             tuple(sorted(unchanged)), tuple(sorted(kept)), leave)


def apply_collection(gate, request, preview, *, policy_revision, actor, device, now):
    """Apply one reviewed preview, item by item.

    status is "restored", "nothing_to_do", "refused" (nothing was written) or
    "stopped" (look at done, stopped_at and not_started).
    """
    if not isinstance(gate, FixturePolicyGate) or type(preview) is not CollectionPreview:
        raise ValueError("invalid fixture restore request")
    journal = gate._store.journal
    scope = dict(account=preview.account, collection=preview.collection)
    who = dict(policy_revision=policy_revision, actor=actor, device=device, now=now)

    # Every permission that the run will need, before the first write.
    needed = ["recover"] + ["write"] * any(s.action != "remove" for s in preview.steps) \
        + ["delete"] * any(s.action == "remove" for s in preview.steps)
    for action in needed:
        decision = gate.authorize(revision=policy_revision, actor=actor, device=device,
                                  action=action, now=now, **scope)
        if not decision.allowed:
            return CollectionResult("refused", decision.reason)
    try:
        current = capture_observed(request, **scope)
        rebuilt = (preview_collection_undo(journal, request, current, run_id=preview.source,
                                           leave=preview.leave, **scope) if preview.undo else
                   preview_collection_restore(journal, request, current, receipt_id=preview.source,
                                              leave=preview.leave, **scope))
    except Exception:
        return CollectionResult("refused", "preview_no_longer_valid")
    if rebuilt != preview:
        return CollectionResult("refused", "preview_no_longer_valid")
    if not preview.steps:
        return CollectionResult("nothing_to_do", "no_write_needed")
    try:
        safety = record_observation(journal, current, **scope)
        run = restore_attempts.start(
            journal, resource=restore_attempts.RUN, before=preview.observed_generation,
            target_revision=preview.source, safety_receipt_id=safety, started_at=now, **scope)
    except restore_attempts.UnsettledAttempt:
        return CollectionResult("refused", "earlier_attempt_unsettled")
    except Exception:
        return CollectionResult("refused", "attempt_not_recorded")

    done = []
    for step in preview.steps:
        status, reason = _apply_step(gate, journal, request, step, scope, who, run.attempt_id)
        if status != "restored":
            rest = tuple(s.resource for s in preview.steps[len(done) + 1:])
            return CollectionResult("stopped", reason, tuple(done), step.resource, rest, run.attempt_id,
                                    safety, not _finish(journal, run, "stopped"))
        done.append(step.resource)
    return CollectionResult("restored", "verified_by_read", tuple(done), None, (), run.attempt_id,
                            safety, not _finish(journal, run, "restored"))


def _apply_step(gate, journal, request, step, scope, who, run_id):
    if step.action == "remove":
        result = remove_restored(gate, request, resource=step.resource, revision=step.before,
                                 run_id=run_id, **scope, **who)
        return result.status, result.reason
    try:
        # The collection changed with the previous step, so look again. The
        # item itself must still be as the person saw it in the preview.
        current = capture_observed(request, **scope)
        if step.action == "change":
            item = preview_observed_restore(journal, current, resource=step.resource,
                                            receipt_id=step.receipt_id, **scope)
            before, apply = item.expected_current, apply_observed_restore
        else:
            item = preview_deleted_restore(journal, request, current, resource=step.resource,
                                           receipt_id=step.receipt_id, **scope)
            before, apply = _ABSENT, apply_deleted_restore
        if (before, item.target_revision) != (step.before, step.target):
            raise ValueError("item changed after the preview")
    except Exception:
        return "refused", "item_changed_after_preview"
    result = apply(gate, request, item, run_id=run_id, **who)
    return result.status, result.reason
