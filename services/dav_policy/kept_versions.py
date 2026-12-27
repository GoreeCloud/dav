# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep the old version of every item that an app changes, moves or deletes.

This sits where the engine stores items, so no kind of request gets around it.
The old version is on the disk, encrypted, before the engine touches the item.
A crash in between leaves a kept version of an item that did not change, which
does no harm. When a version cannot be kept, the change is refused.

New items are noted too, without contents. With that, every note after a
moment tells what the collection held at that moment.

Notes end after a set number of days. When space runs out the oldest end
sooner, but none from the last 30 days.

This uses internals of Radicale 3.9.4, like DavEngine.
"""
from contextlib import closing
import sqlite3
import time

from radicale import pathutils
from radicale.storage import multifilesystem

from .recovery import MAX_PAYLOAD
from .snapshots import _identifier

DAY = 86400
RECENT = 30 * DAY
MAX_ROWS = 1_000_000
MAX_BYTES = 512 * 1024 * 1024


class NotKept(Exception):
    """The old version cannot be kept, so the change must not happen."""


class KeptVersions:
    def __init__(self, journal, *, days, clock=lambda: int(time.time())):
        if journal.codec is None or type(days) is not int or not 1 <= days <= 3660:
            raise ValueError("needs an encrypted journal and 1 to 3660 days")
        self._journal, self._days, self._clock = journal, days, clock
        # Which device is asking right now. The sign-in sets this; an administrator's tool has none.
        self.who = lambda: None
        with closing(journal._connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO kept_since VALUES (1,0,?)", (clock(),))

    def keep(self, changes):
        """Each change is (path of the collection, item name, old item or None, "new", "changed" or "deleted")."""
        journal, now = self._journal, self._clock()
        try:
            with closing(journal._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                self._end_old(db, now)
                for path, name, old, what in changes:
                    account, collection = path.strip("/").split("/")
                    key = tuple(_identifier(x) for x in (account, collection, name))
                    revision, stored = None, b""
                    if old is not None:
                        revision, payload = old.etag, old.serialize().encode()
                        if len(payload) > MAX_PAYLOAD:
                            raise NotKept("item too large")
                        # A restore may have kept the same version, for good.
                        if db.execute("SELECT 1 FROM revisions WHERE account=? AND collection=? AND resource=? "
                                      "AND revision=?", (*key, revision)).fetchone() is None:
                            stored = journal.codec.seal(("kept-version", *key, revision, str(now)), payload)
                    self._make_room(db, len(stored), now)
                    db.execute("INSERT INTO kept_versions (account,collection,resource,revision,at,what,payload,who) "
                               "VALUES (?,?,?,?,?,?,?,?)", (*key, revision, now, what, stored, self.who()))
        except (sqlite3.Error, OSError) as problem:
            raise NotKept(type(problem).__name__) from None

    def end_old(self):
        with closing(self._journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._end_old(db, self._clock())

    def _end_old(self, db, now):
        self._delete(db, "at < ?", (now - self._days * DAY,))

    @staticmethod
    def _delete(db, which, values):
        number, at = db.execute(f"SELECT max(number), max(at) FROM kept_versions WHERE {which}", values).fetchone()
        if number is None:
            return False
        db.execute("UPDATE kept_since SET number=max(number,?), at=max(at,?)", (number, at))
        db.execute(f"DELETE FROM kept_versions WHERE {which}", values)
        return True

    def _make_room(self, db, size, now):
        journal = self._journal
        while True:
            rows, used = db.execute("SELECT rows, bytes FROM journal_totals WHERE name='kept_versions'").fetchone()
            if (rows < MAX_ROWS and used + size <= MAX_BYTES
                    and journal._stored_bytes(db) + journal._reserved_bytes(db) + size <= journal.max_stored_bytes):
                return
            if not self._delete(db, "number IN (SELECT number FROM kept_versions WHERE at < ? "
                                    "ORDER BY at, number LIMIT 100)", (now - RECENT,)):
                raise NotKept("no space")

    def list(self, account, collection, *, item=None, limit=100):
        """The latest changes first, without contents."""
        with closing(self._journal._connect()) as db:
            rows = db.execute("SELECT number, at, resource, what, revision, who FROM kept_versions WHERE account=? "
                              "AND collection=? AND (? IS NULL OR resource=?) ORDER BY number DESC LIMIT ?",
                              (account, collection, item, item, limit)).fetchall()
        return [dict(zip(("change", "at", "item", "what", "old_version", "who"), row)) for row in rows]

    @property
    def days(self):
        return self._days

    def since(self):
        """From when on everything was kept."""
        with closing(self._journal._connect()) as db:
            return db.execute("SELECT at FROM kept_since").fetchone()[0]

    def first_after(self, account, collection, at):
        """The number of the first change after this time, or None."""
        with closing(self._journal._connect()) as db:
            db.execute("BEGIN")
            if at < db.execute("SELECT at FROM kept_since").fetchone()[0]:
                raise ValueError("the history does not go back that far")
            return db.execute("SELECT min(number) FROM kept_versions WHERE account=? AND collection=? AND at>?",
                              (account, collection, at)).fetchone()[0]

    def state_before(self, account, collection, number):
        """Item names with their version just before this change, None for not there.

        Items that did not change since then are not in it.
        """
        with closing(self._journal._connect()) as db:
            db.execute("BEGIN")
            if number <= db.execute("SELECT number FROM kept_since").fetchone()[0]:
                raise ValueError("the history does not go back that far")
            rows = db.execute("SELECT number, resource, revision FROM kept_versions WHERE account=? AND collection=? "
                              "AND number>=? ORDER BY number DESC", (account, collection, number)).fetchall()
        if not rows or rows[-1][0] != number:
            raise ValueError("no such change in this collection")
        # The oldest of these changes comes last and so decides.
        return {name: version for _, name, version in rows}


def storage_with(history):
    """The engine's storage, for the setting "type"."""

    class Collection(multifilesystem.Collection):
        def upload(self, href, item):
            old = self._get(href)
            if pathutils.is_safe_filesystem_path_component(href) and (old is None or old.etag != item.etag):
                history.keep([(self.path, href, old, "new" if old is None else "changed")])
            return super().upload(href, item)

        def delete(self, href=None):
            if href is None:
                raise NotKept("whole collections are not deleted")
            old = self._get(href)
            if old is not None:
                history.keep([(self.path, href, old, "deleted")])
            super().delete(href)

    class Storage(multifilesystem.Storage):
        _collection_class = Collection
        kept_versions = history

        def move(self, item, to_collection, to_href):
            target = to_collection._get(to_href)
            history.keep([(item.collection.path, item.href, item, "deleted"),
                          (to_collection.path, to_href, target, "new" if target is None else "changed")])
            super().move(item, to_collection, to_href)

        def move_collection(self, collection, to_path):
            raise NotKept("whole collections are not moved")

        def create_collection(self, href, items=None, props=None):
            if items is not None:
                raise NotKept("whole collections are not replaced")
            return super().create_collection(href, items, props)
    return Storage
