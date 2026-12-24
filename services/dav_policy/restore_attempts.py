# SPDX-License-Identifier: GPL-3.0-or-later
"""A lasting note that a restore was about to write, and how it ended.

The note is stored before the write. If the program stops at any point after
that, the attempt stays open and names the item to check. While it is open,
no other restore of the same item can start.

A restore of a whole collection is a run. The run has a note of its own, with
"*" as its item, and every item note names the run. While a run is open, only
its own items can be written.

An attempt has a "started" row and later a "finished" row. Rows are encrypted
and never changed. The finished row is small and is allowed past the storage
limit, so that a full journal cannot keep an attempt open.

This records attempts; it does not write to a collection.
"""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
import secrets

from .encrypted_recovery import FixturePayloadCodec
from .recovery import MAX_RECORDS, RecoveryJournal
from .snapshots import _identifier

OUTCOMES = frozenset({"restored", "not_applied", "differs", "not_sent", "stopped"})
RUN = "*"
_ROW = "INSERT INTO restore_attempts VALUES (?,?,?,?,?,?)"


class UnsettledAttempt(Exception):
    """An earlier attempt has no known outcome."""


@dataclass(frozen=True)
class Attempt:
    account: str
    collection: str
    attempt_id: str
    resource: str
    # Versions, or "absent". For a run: the collection's state, and what it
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
    db.execute(_ROW, (*scope, attempt_id, stage, stored, sha256(stored).hexdigest()))


def _open_in(journal, db, scope):
    rows = db.execute(
        "SELECT attempt_id,payload,digest FROM restore_attempts AS a "
        "WHERE account=? AND collection=? AND stage='started' AND NOT EXISTS ("
        "SELECT 1 FROM restore_attempts AS f WHERE f.account=a.account AND f.collection=a.collection "
        "AND f.attempt_id=a.attempt_id AND f.stage='finished') ORDER BY attempt_id", scope).fetchall()
    found = []
    for attempt_id, stored, digest in rows:
        fields = json.loads(journal._decode(
            ("restore-attempt", *scope, attempt_id, "started"), stored, digest))
        found.append(Attempt(*scope, attempt_id, **fields))
    return tuple(found)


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
        started, finished = (db.execute(
            "SELECT count(*) FROM restore_attempts WHERE stage=?", (stage,)).fetchone()[0]
            for stage in ("started", "finished"))
        # Every open attempt keeps room for its finished row.
        if 2 * started + 2 > MAX_RECORDS or finished > started:
            raise ValueError("fixture attempt capacity reached")
        _insert(journal, db, scope, attempt.attempt_id, "started", {
            "resource": resource, "before": before, "target_revision": target_revision,
            "safety_receipt_id": safety_receipt_id, "started_at": started_at, "run_id": run_id})
    return attempt


def finish(journal, attempt, outcome):
    """Close an open attempt with a known outcome. It cannot be changed later."""
    _journal(journal)
    if type(attempt) is not Attempt or outcome not in OUTCOMES:
        raise ValueError("invalid fixture attempt")
    scope = attempt.account, attempt.collection
    with closing(journal._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if attempt not in _open_in(journal, db, scope):
            raise ValueError("fixture attempt is not open")
        _insert(journal, db, scope, attempt.attempt_id, "finished", {"outcome": outcome})


def outcome(journal, *, account, collection, attempt_id):
    """The recorded outcome, or None while the attempt is open."""
    _journal(journal)
    scope = tuple(_identifier(v) for v in (account, collection, attempt_id))
    with closing(journal._connect()) as db:
        db.execute("BEGIN")
        rows = dict((stage, (stored, digest)) for stage, stored, digest in db.execute(
            "SELECT stage,payload,digest FROM restore_attempts "
            "WHERE account=? AND collection=? AND attempt_id=?", scope))
        if "started" not in rows:
            raise KeyError("restore attempt unavailable")
        if "finished" not in rows:
            return None
        return json.loads(journal._decode(("restore-attempt", *scope, "finished"), *rows["finished"]))["outcome"]


def run_items(journal, *, account, collection, run_id):
    """The items of one run with their outcomes, None while an item is open."""
    _journal(journal)
    scope = tuple(_identifier(v) for v in (account, collection))
    _identifier(run_id)
    with closing(journal._connect()) as db:
        db.execute("BEGIN")
        rows = {}
        for attempt_id, stage, stored, digest in db.execute(
                "SELECT attempt_id,stage,payload,digest FROM restore_attempts "
                "WHERE account=? AND collection=?", scope):
            rows.setdefault(attempt_id, {})[stage] = json.loads(journal._decode(
                ("restore-attempt", *scope, attempt_id, stage), stored, digest))
    if run_id not in rows or rows[run_id]["started"]["resource"] != RUN:
        raise KeyError("restore run unavailable")
    items = [(Attempt(*scope, attempt_id, **stages["started"]), stages.get("finished", {}).get("outcome"))
             for attempt_id, stages in rows.items() if stages["started"].get("run_id") == run_id]
    return tuple(sorted(items, key=lambda item: item[0].resource))
