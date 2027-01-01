# SPDX-License-Identifier: GPL-3.0-or-later
"""Tells a signed-in device whose calendars these are, and who changed an entry last.

A calendar app only sees a calendar called "Family". With this, DAV Connect can
say "Shared by Anna", and in a conflict whose change the other one was. It says
only what concerns a place that the person and the device may read right now,
and nothing about contents. The names are what the administrator calls people.
None of them comes from GoreeCloud Identity by itself.
"""
from contextlib import closing

from .device_keys import FULL, _NAME
from .identifiers import validate_identifier
from .privacy import PERSON
from .shared_with_me import SIGN

MAX_NAME = 60


class Names:
    """What people are called. Without a name it is their account, with a capital letter."""

    def __init__(self, journal):
        self._journal = journal

    def call(self, person, name):
        """For an administrator on this computer. No request leads here."""
        if type(person) is not str or not _NAME.fullmatch(person) or len(validate_identifier(name)) > MAX_NAME:
            raise ValueError("invalid name")
        stored = self._journal.codec.seal(("person-name", person), name.strip().encode())
        with closing(self._journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._journal._check_capacity(db, self._journal._stored_bytes(db), stored)
            # Not "INSERT OR REPLACE": that would count the old row for ever.
            db.execute("INSERT INTO person_names VALUES (?,?) ON CONFLICT(person) DO UPDATE SET payload=excluded.payload", (person, stored))

    def forget(self, person):
        with closing(self._journal._connect()) as db, db:
            db.execute("DELETE FROM person_names WHERE person=?", (person,))

    def of(self, person):
        with closing(self._journal._connect()) as db:
            row = db.execute("SELECT payload FROM person_names WHERE person=?", (person,)).fetchone()
        return person[:1].upper() + person[1:] if row is None else self._journal.codec.open(("person-name", person), row[0]).decode()


class Whose:
    def __init__(self, gate, keys, names, history):
        self._gate, self._keys, self._names, self._history = gate, keys, names, history

    def _may_read(self, key, account, collection, now):
        return "read" in self._gate.allowed(account=account, collection=collection, actor=key.actor, device=key.device,
                                            limit=frozenset(key.actions), now=now)

    def places(self, key, *, now):
        """Each place under the address that this person's apps use. "by" is null for one's own."""
        found = []
        for account, collection in self._gate.collections():
            if not self._may_read(key, account, collection, now):
                continue
            if account == key.actor:
                others = self._gate.people(account, collection) - {account}
                found.append({"path": f"/{account}/{collection}/", "by": None, "others_write": any(
                    "write" in self._gate.allowed(account=account, collection=collection, actor=person, device=PERSON,
                                                  limit=FULL, now=now) for person in others)})
            else:
                found.append({"path": f"/{key.actor}/{account}{SIGN}{collection}/", "by": self._names.of(account), "others_write": True})
        return found

    def last_change(self, key, path, *, now):
        """Who changed or deleted this item last. None when it is unknown or none of the caller's business."""
        parts = path.split("/")
        if len(parts) != 4 or parts[0] or not parts[3]:
            return None
        _, account, collection, item = parts
        if SIGN in collection and account == key.actor:
            account, _, collection = collection.partition(SIGN)
        if not self._may_read(key, account, collection, now):
            return None
        last = next(iter(self._history.list(account, collection, item=item, limit=1)), None)
        device = last and next((k for k in self._keys.list() if k.key_id == last["who"]), None)
        if device is None:
            return None
        you = device.actor == key.actor
        # The devices of others are nobody's business. One's own have a name that helps.
        return {"at": last["at"], "you": you, "by": self._names.of(device.actor), "device": device.device if you else None}
