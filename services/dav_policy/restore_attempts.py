# SPDX-License-Identifier: GPL-3.0-or-later
"""A lasting note that a restore was about to write, and how it ended.

The note is stored before the write. If the program stops at any point after
that, the attempt stays open and names the item to check. While it is open,
no other restore of the same item can start.

A restore of a whole collection is a run. The run has a note of its own, with
"*" as its item, and every item note names the run. While a run is open, only
its own items can be written.

An attempt has a "started" row and later a "finished" row. In between, the
write fence adds "admitted" when it hands the write to the storage engine and
"ended" when the engine has answered. Rows are encrypted and never changed.
Only the started row counts against the storage limit, so that a full journal
cannot keep an attempt open. restore_open lists the open attempts, so that
finding them stays quick when there are many finished ones.

This records attempts; it does not write to a collection.
"""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
import secrets

from .encrypted_recovery import FixturePayloadCodec
from .recovery import MAX_ATTEMPTS, RecoveryJournal
from .snapshots import _identifier

OUTCOMES = frozenset({"restored", "not_applied", "differs", "not_sent", "stopped"})
RUN = "*"
ABSENT = "absent"
_TABLES = {"started": "restore_attempts", "finished": "restore_attempts",
           "admitted": "restore_progress", "ended": "restore_progress"}


class UnsettledAttempt(Exception):
    """An earlier attempt has no known outcome."""


@dataclass(frozen=True)
class Attempt:
    account: str
    collection: str
    attempt_id: str
    resource: str
    # Versions, or ABSENT. For a run: the collection's state, and what it
    # returns to (a receipt, or the run that it undoes).
    before: str
    target_revision: str
    safety_receipt_id: str
    started_at: int
    run_id: str | None = None


def _journal(journal):
    if not isinstance(journal, RecoveryJournal) or not isinstance(journal.codec, FixturePayloadCodec):
        raise ValueError("encrypted fixture journal required")


def _insert(journal, db, scope, attempt_id, stage, document):
    raw = json.dumps(document, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    stored = journal.codec.seal(("restore-attempt", *scope, attempt_id, stage), raw)
    if stage == "started":
        journal._check_capacity(db, journal._stored_bytes(db), stored)
    db.execute(f"INSERT INTO {_TABLES[stage]} VALUES (?,?,?,?,?,?)",
               (*scope, attempt_id, stage, stored, sha256(stored).hexdigest()))


def _row(journal, db, scope, attempt_id, stage):
    row = db.execute(f"SELECT payload,digest FROM {_TABLES[stage]} WHERE account=? AND collection=? "
                     "AND attempt_id=? AND stage=?", (*scope, attempt_id, stage)).fetchone()
    if row is None:
        return None
    return json.loads(journal._decode(("restore-attempt", *scope, attempt_id, stage), *row))


def _open_in(journal, db, scope, only=None):
    ids = [row[0] for row in db.execute(
        "SELECT attempt_id FROM restore_open WHERE account=? AND collection=? ORDER BY attempt_id", scope)]
    found = []
    for attempt_id in ids:
        if only is None or attempt_id == only:
            fields = _row(journal, db, scope, attempt_id, "started")
            if fields is None:
                raise ValueError("fixture attempt is damaged")
            found.append(Attempt(*scope, attempt_id, **fields))
    return tuple(found)


def _close(journal, db, attempt, outcome):
    scope = attempt.account, attempt.collection
    _insert(journal, db, scope, attempt.attempt_id, "finished", {"outcome": outcome})
    db.execute("DELETE FROM restore_open WHERE account=? AND collection=? AND attempt_id=?",
               (*scope, attempt.attempt_id))


def _still_open(journal, db, attempt):
    if type(attempt) is not Attempt or attempt not in _open_in(
            journal, db, (attempt.account, attempt.collection), attempt.attempt_id):
        raise ValueError("fixture attempt is not open")


def open_attempts(journal, *, account, collection):
    """Attempts without a known outcome, each naming the item to check."""
    _journal(journal)
    scope = _identifier(account), _identifier(collection)
    with closing(journal._connect()) as db:
        db.execute("BEGIN")
        return _open_in(journal, db, scope)


def start(journal, *, account, collection, resource, before, target_revision,
          safety_receipt_id, started_at, run_id=None):
    """Store the note, or refuse while an open attempt stands in the way."""
    _journal(journal)
    scope = _identifier(account), _identifier(collection)
    for value in (resource, before, target_revision, safety_receipt_id, *([run_id] if run_id else [])):
        _identifier(value)
    if type(started_at) is not int or started_at < 0:
        raise ValueError("invalid fixture time")
    attempt = Attempt(*scope, secrets.token_hex(16), resource, before, target_revision,
                      safety_receipt_id, started_at, run_id)
    with closing(journal._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for other in _open_in(journal, db, scope):
            own_run = other.resource == RUN and other.attempt_id == run_id
            if other.resource == resource or resource == RUN or (other.resource == RUN and not own_run):
                raise UnsettledAttempt()
        if db.execute("SELECT count(*) FROM restore_attempts WHERE stage='started'").fetchone()[0] >= MAX_ATTEMPTS:
            raise ValueError("fixture attempt capacity reached")
        _insert(journal, db, scope, attempt.attempt_id, "started", {
            "resource": resource, "before": before, "target_revision": target_revision,
            "safety_receipt_id": safety_receipt_id, "started_at": started_at, "run_id": run_id})
        db.execute("INSERT INTO restore_open VALUES (?,?,?)", (*scope, attempt.attempt_id))
    return attempt


def finish(journal, attempt, outcome):
    """Close an open attempt with a known outcome. It cannot be changed later."""
    _journal(journal)
    if outcome not in OUTCOMES:
        raise ValueError("invalid fixture attempt")
    with closing(journal._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _still_open(journal, db, attempt)
        _close(journal, db, attempt, outcome)


def admit(journal, *, account, collection, attempt_id, instance, matches):
    """For the write fence: mark an open attempt as handed to the engine.

    Returns the attempt once. None when it is closed, unknown, a run, already
    admitted, or not the write that matches accepts.
    """
    _journal(journal)
    scope = tuple(_identifier(v) for v in (account, collection))
    with closing(journal._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        found = _open_in(journal, db, scope, _identifier(attempt_id))
        if (not found or found[0].resource == RUN or not matches(found[0])
                or _row(journal, db, scope, attempt_id, "admitted") is not None):
            return None
        _insert(journal, db, scope, attempt_id, "admitted", {"instance": instance})
        return found[0]


def mark_ended(journal, attempt):
    """For the write fence: the engine has answered and is done with the write."""
    with closing(journal._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _insert(journal, db, (attempt.account, attempt.collection), attempt.attempt_id, "ended", {})


def close_unadmitted(journal, attempt):
    """Close an attempt whose write never came to the engine.

    True when it was closed as "not_applied". From then on the fence refuses
    the write, also when it is still on its way.
    """
    _journal(journal)
    with closing(journal._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _still_open(journal, db, attempt)
        scope = attempt.account, attempt.collection
        if _row(journal, db, scope, attempt.attempt_id, "admitted") is not None:
            return False
        _close(journal, db, attempt, "not_applied")
        return True


def writing(journal, attempt):
    """The server instance that has the write now, or None when it is done."""
    _journal(journal)
    scope = attempt.account, attempt.collection
    with closing(journal._connect()) as db:
        db.execute("BEGIN")
        admitted = _row(journal, db, scope, attempt.attempt_id, "admitted")
        if admitted is None or _row(journal, db, scope, attempt.attempt_id, "ended") is not None:
            return None
        return admitted["instance"]


def outcome(journal, *, account, collection, attempt_id):
    """The recorded outcome, or None while the attempt is open."""
    _journal(journal)
    scope = _identifier(account), _identifier(collection)
    with closing(journal._connect()) as db:
        db.execute("BEGIN")
        if _row(journal, db, scope, _identifier(attempt_id), "started") is None:
            raise KeyError("restore attempt unavailable")
        finished = _row(journal, db, scope, attempt_id, "finished")
        return None if finished is None else finished["outcome"]


def run_items(journal, *, account, collection, run_id):
    """The items of one run with their outcomes, None while an item is open."""
    _journal(journal)
    scope = _identifier(account), _identifier(collection)
    with closing(journal._connect()) as db:
        db.execute("BEGIN")
        run = _row(journal, db, scope, _identifier(run_id), "started")
        if run is None or run["resource"] != RUN:
            raise KeyError("restore run unavailable")
        items = []
        for attempt_id, in db.execute("SELECT attempt_id FROM restore_attempts WHERE account=? "
                                      "AND collection=? AND stage='started'", scope).fetchall():
            fields = _row(journal, db, scope, attempt_id, "started")
            if fields.get("run_id") == run_id:
                finished = _row(journal, db, scope, attempt_id, "finished")
                items.append((Attempt(*scope, attempt_id, **fields), finished and finished["outcome"]))
    return tuple(sorted(items, key=lambda item: item[0].resource))
