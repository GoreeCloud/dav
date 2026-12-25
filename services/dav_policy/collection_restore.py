# SPDX-License-Identifier: GPL-3.0-or-later
"""Return a whole synthetic collection to an earlier state, and undo that.

A preview lists every change before anything is written:
 - "change": the item goes back to its earlier version;
 - "bring_back": the server says that the item is gone, and it is created again;
 - "remove": only in an undo, an item that DAV itself brought back.
Items that are kept as they are now are listed with the reason.

The restore is one step on the server: all of the preview or nothing of it.
It happens only when the collection is still exactly as the preview showed it.
See engine for how, and write_fence for why it cannot arrive late.

Limits: at most 10,000 items and 64 MiB, like every observation.
"""
from dataclasses import dataclass

from . import restore_attempts, write_fence
from .dav_observation import _LIST_REQUEST, _known, _scope, capture_observed
from .guarded_restore import _TYPES, _finish, _read, _settle
from .observation_history import _validate, record_observation, verify_observation_receipt
from .policy_gate import FixturePolicyGate
from .restore_attempts import ABSENT


@dataclass(frozen=True)
class Step:
    action: str
    resource: str
    # Versions, or ABSENT.
    before: str
    target: str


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
    # Name this run to undo it.
    run_id: str | None = None
    safety_receipt_id: str | None = None
    # True when the outcome is not known yet. Use settle_attempt.
    run_open: bool = False


def _leave(names):
    names = tuple(sorted(set(names)))
    if any(type(n) is not str for n in names):
        raise ValueError("invalid fixture resource")
    return names


def _step(name, before, target):
    action = "remove" if target == ABSENT else "bring_back" if before == ABSENT else "change"
    return Step(action, name, before, target)


def preview_collection_restore(journal, request, current, *, account, collection,
                               receipt_id, leave=()):
    """List every change that would return the collection to a receipt.

    An item that is missing from the list but not confirmed as deleted makes
    the preview fail. Name an item in leave to restore everything else.
    """
    _validate(journal, current, account, collection)
    receipt = verify_observation_receipt(journal, account=account, collection=collection, receipt_id=receipt_id)
    return preview_towards(journal, request, current, {r["resource"]: r["revision"] for r in receipt["resources"]},
                           receipt_id, leave)


def preview_towards(journal, request, current, then, receipt_id, leave=()):
    """The preview of a restore to these versions, which receipt_id will name."""
    leave, account, collection = _leave(leave), current.account, current.collection
    now = {r.resource: r.revision for r in current.revisions}
    steps, unchanged, kept = [], [], [(name, "added_later") for name in now.keys() - then.keys()]
    for name, target in then.items():
        if name in leave:
            kept.append((name, "left_on_request"))
        elif now.get(name) == target:
            unchanged.append(name)
        elif name[-4:] not in _TYPES:
            raise ValueError("unsupported resource type")
        else:
            before = now.get(name) or _read(request, _scope(account, collection) + name)[0]
            if name not in now and before != ABSENT:
                raise ValueError("resource not confirmed as deleted")
            steps.append(_step(name, before, target))
    return _preview(journal, current, receipt_id, False, steps, unchanged, kept, leave)


def preview_collection_undo(journal, request, current, *, account, collection, run_id, leave=()):
    """List what would undo one run. Items that changed after it are kept."""
    leave = _leave(leave)
    _validate(journal, current, account, collection)
    run, outcome = restore_attempts.get_run(journal, account=account, collection=collection, run_id=run_id)
    if outcome is None:
        raise ValueError("fixture run is not settled")
    if outcome not in ("restored", "differs"):
        raise ValueError("fixture run changed nothing")
    now = {r.resource: r.revision for r in current.revisions}
    steps, kept = [], []
    for name, before, target in run.steps:
        found = now.get(name) or _read(request, _scope(account, collection) + name)[0]
        if found is None:
            raise ValueError("resource cannot be read")
        if name in leave:
            kept.append((name, "left_on_request"))
        elif found != target:
            kept.append((name, "changed_later"))
        else:
            steps.append(_step(name, target, before))
    return _preview(journal, current, run_id, True, steps, [], kept, leave)


def _preview(journal, current, source, undo, steps, unchanged, kept, leave):
    # An event that was moved or copied to another name is still there. The
    # server would refuse a second one with the same UID, and so the whole run.
    wanted = {s.resource: s.target for s in steps if s.action == "bring_back"}
    if wanted:
        replaced = {s.resource for s in steps}
        present = set().union(*(_uids(r.payload.decode("utf-8")) for r in current.revisions
                                if r.resource not in replaced))
        for name, text in _known(journal, current.account, current.collection, wanted).items():
            if _uids(text) & present:
                steps = [s for s in steps if s.resource != name]
                kept.append((name, "present_under_another_name"))
    return CollectionPreview(current.account, current.collection, current.generation, source, undo,
                             tuple(sorted(steps, key=lambda s: s.resource)),
                             tuple(sorted(unchanged)), tuple(sorted(kept)), leave)


def _uids(text):
    """UIDs of the events, tasks or contacts; an alarm has a UID of its own."""
    found, inside = set(), []
    for line in text.replace("\r\n ", "").replace("\r\n\t", "").split("\r\n"):
        name, _, value = line.partition(":")
        name = name.partition(";")[0].upper()
        if name == "BEGIN":
            inside.append(value.upper())
        elif name == "END":
            inside = inside[:-1]
        elif name == "UID" and len(inside) == (1 if inside[:1] == ["VCARD"] else 2):
            found.add(value)
    return found


def apply_collection(gate, request, preview, *, policy_revision, actor, device, now):
    """Apply one reviewed preview in one step.

    status is "restored", "nothing_to_do", "refused" (nothing was sent),
    "not_applied" (nothing was changed) or "unconfirmed". Results carry no
    item contents.
    """
    if not isinstance(gate, FixturePolicyGate) or type(preview) is not CollectionPreview:
        raise ValueError("invalid fixture restore request")
    journal = gate._store.journal
    scope = dict(account=preview.account, collection=preview.collection)
    path = _scope(**scope)
    needed = ["recover"] + ["write"] * any(s.action != "remove" for s in preview.steps) \
        + ["delete"] * any(s.action == "remove" for s in preview.steps)

    def refusal():
        for action in needed:
            decision = gate.authorize(revision=policy_revision, actor=actor, device=device,
                                      action=action, now=now, **scope)
            if not decision.allowed:
                return decision.reason
        return None
    if reason := refusal():
        return CollectionResult("refused", reason)
    try:
        current = capture_observed(request, journal=journal, **scope)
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
        headers, _ = request("PROPFIND", path, _LIST_REQUEST, expected=207, HTTP_DEPTH="0",
                             **{write_fence.HEADER: write_fence.CHECK})
    except Exception:
        headers = None
    if not write_fence.guards(journal, headers):
        return CollectionResult("refused", "no_write_fence")
    try:
        safety = record_observation(journal, current, **scope)
    except Exception:
        return CollectionResult("refused", "current_version_not_preserved")
    try:
        run = restore_attempts.start(
            journal, resource=restore_attempts.RUN, before=preview.observed_generation,
            target_revision=preview.source, safety_receipt_id=safety, started_at=now,
            steps=tuple((s.resource, s.before, s.target) for s in preview.steps), **scope)
    except restore_attempts.UnsettledAttempt:
        return CollectionResult("refused", "earlier_attempt_unsettled", None, safety)
    except Exception:
        return CollectionResult("refused", "attempt_not_recorded", None, safety)
    if reason := refusal():
        return CollectionResult("refused", reason, run.attempt_id, safety,
                                not _finish(journal, run, "not_sent"))
    try:
        request("POST", path, expected=204, HTTP_IF_MATCH=run.before,
                **{write_fence.HEADER: run.attempt_id})
    except Exception:
        # _settle finds out what happened; the error text may hold private data.
        pass
    status, reason, still_open = _settle(journal, request, run)
    return CollectionResult(status, reason, run.attempt_id, safety, still_open)
