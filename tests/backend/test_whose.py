# SPDX-License-Identifier: GPL-3.0-or-later
"""Whose is it, and who changed it last? Only for those who may read it.

The people and permissions are those of test_device_access: Ben may read and
write Anna's "home" and knows nothing of "private". Her watch may not read
"private" either.
"""
from contextlib import closing
import importlib.util
import json
from pathlib import Path
import sqlite3
import unittest

spec = importlib.util.spec_from_file_location("whose_base", Path(__file__).with_name("test_device_access.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from services.dav_policy.device_api import LAST, PLACES, DeviceApi, People  # noqa: E402 (path set by base)
from services.dav_policy.whose import Names, Whose  # noqa: E402

HOME, PRIVATE, PERSON, event = base.HOME, base.PRIVATE, base.PERSON, base.event
SEEN = "/ben/anna~home/"
ANNA, WATCH, BEN, CLEO = ("anna", "phone"), ("anna", "watch"), ("ben", "phone"), ("cleo", "phone")


class WhoseTests(base.DeviceAccessTests):
    def setUp(self):
        super().setUp()
        self.names = Names(self.journal)
        whose = Whose(self.gate, self.keys, self.names, self.engine._storage.kept_versions)
        self.app = DeviceApi(self.app, self.keys, People(self.journal), whose=whose, clock=lambda: self.time)

    def ask(self, path, who, expected=200):
        return json.loads(self.send("GET", path, who=who, expected=expected)[1])

    def places(self, who):
        return {p["path"]: (p["by"], p["others_write"]) for p in self.ask(PLACES, who)["places"]}

    def last(self, path, who, expected=200):
        return self.ask(LAST + path, who, expected)

    def test_whose_a_calendar_is(self):
        self.assertEqual(self.places(BEN), {SEEN: ("Anna", True)})
        self.assertEqual(self.places(ANNA), {HOME: (None, True), PRIVATE: (None, False)})
        self.assertEqual(self.places(CLEO), {"/cleo/home/": (None, False)})
        self.assertEqual(set(self.places(WATCH)), {HOME}, "what was withdrawn from the watch")
        self.names.call("anna", "Anna López")
        self.assertEqual(self.places(BEN)[SEEN][0], "Anna López")
        self.names.forget("anna")
        self.assertEqual(self.places(BEN)[SEEN][0], "Anna")

    def test_it_follows_the_permissions(self):
        self.store.set_grant("anna", "home", self.store.current("anna", "home").revision, base.Grant("ben", PERSON, frozenset(("read",)), 2000))
        self.assertEqual(self.places(ANNA)[HOME], (None, False), "a guest who only looks changes nothing")
        self.assertEqual(self.places(BEN), {SEEN: ("Anna", True)})
        self.time = 2000
        self.assertEqual(self.places(BEN), {})
        self.last(SEEN + "a.ics", BEN, 404)

    def test_who_changed_it_last(self):
        self.assertEqual(self.last(SEEN + "a.ics", BEN), {"at": 1000, "you": False, "by": "Anna", "device": None})
        self.assertEqual(self.last(HOME + "a.ics", BEN)["by"], "Anna")
        self.assertEqual(self.last(HOME + "a.ics", WATCH), {"at": 1000, "you": True, "by": "Anna", "device": "phone"})
        self.time = 1500
        self.send("PUT", SEEN + "a.ics", event("a", "By Ben"), who=BEN, expected=204)
        self.assertEqual(self.last(HOME + "a.ics", ANNA), {"at": 1500, "you": False, "by": "Ben", "device": None})
        self.send("DELETE", HOME + "a.ics", expected=200)
        self.assertEqual((self.last(SEEN + "a.ics", BEN)["by"], self.last(HOME + "a.ics", ANNA)["device"]), ("Anna", "phone"))
        # Also after the device is gone.
        self.keys.revoke(self.issued[ANNA].key_id, now=self.time)
        self.assertEqual(self.last(SEEN + "a.ics", BEN)["by"], "Anna")

    def test_nobody_learns_about_what_they_may_not_read(self):
        self.send("PUT", PRIVATE + "p.ics", event("p", "Secret"), expected=201)
        for who, path in ((BEN, PRIVATE + "p.ics"), (BEN, "/ben/anna~private/p.ics"), (WATCH, PRIVATE + "p.ics"), (CLEO, HOME + "a.ics"), (CLEO, SEEN + "a.ics"),
                          (BEN, SEEN), (BEN, SEEN + "missing.ics"), (BEN, SEEN + "a.ics/x"), (BEN, "/ben/anna~/a.ics"), (BEN, "/ben"), (BEN, "/"), (BEN, "//home/a.ics")):
            self.assertEqual(self.last(path, who, 404), {"error": "not_found"}, path)
        for path in (PLACES, LAST + HOME + "a.ics"):
            for who, password in ((None, None), (ANNA, "wrong"), (BEN, self.passwords[ANNA])):
                headers, text = self.send("GET", path, who=who, password=password, expected=401)
                self.assertIn("Basic", headers["WWW-Authenticate"])
                self.assertNotIn("anna", text.lower())
            for method in ("PUT", "POST", "DELETE", "PROPFIND"):
                self.send(method, path, who=ANNA, expected=405)
            self.assertEqual(self.send("GET", path, who=ANNA, expected=200)[0]["Cache-Control"], "no-store")

    def test_a_journal_from_before(self):
        """Older notes do not say who it was, and that is all that is missing."""
        with closing(sqlite3.connect(self.journal.path)) as db, db:
            db.execute("ALTER TABLE kept_versions DROP COLUMN who")
        again = base.base.RecoveryJournal(self.journal.path, codec=self.journal.codec)
        with closing(again._connect()) as db:
            self.assertEqual([row[0] for row in db.execute("SELECT who FROM kept_versions")], [None])
        self.last(HOME + "a.ics", ANNA, 404)
        self.send("PUT", HOME + "a.ics", event("a", "New"), expected=204)
        self.assertEqual(self.last(HOME + "a.ics", ANNA)["device"], "phone")

    def test_a_data_folder_from_before_anybody_could_wait(self):
        """It gets the new tables, and the version before still works with them."""
        with closing(sqlite3.connect(self.journal.path)) as db, db:
            for table in ("identity_waiting", "identity_former"):
                db.execute(f"DROP TABLE {table}")
                db.execute("DELETE FROM journal_totals WHERE name=?", (table,))
        again = base.base.RecoveryJournal(self.journal.path, codec=self.journal.codec)
        with closing(again._connect()) as db, db:
            self.assertEqual(again._rows(db, "identity_waiting"), 0)
            for event, rows in (("INSERT INTO identity_waiting VALUES ('a', 'xx')", 1), ("UPDATE identity_waiting SET payload='xxx'", 1), ("DELETE FROM identity_waiting", 0)):
                db.execute(event)
                self.assertEqual(again._rows(db, "identity_waiting"), rows)

    def test_a_new_name_takes_the_place_of_the_old_one(self):
        with closing(self.journal._connect()) as db:
            before = self.journal._rows(db, "person_names"), self.journal._stored_bytes(db)
        for name in ("Anna", "Anne", "Anja"):
            self.names.call("zora", name)
        with closing(self.journal._connect()) as db:
            size = db.execute("SELECT length(payload) FROM person_names WHERE person='zora'").fetchone()[0]
            self.assertEqual((self.journal._rows(db, "person_names"), self.journal._stored_bytes(db)), (before[0] + 1, before[1] + size))

    def test_names(self):
        for person, name in (("anna", ""), ("anna", " "), ("anna", "x" * 61), ("anna", "a\nb"), ("anna", "a\u202eb"), ("a/b", "Anna"), ("", "Anna"), ("anna", None)):
            with self.subTest((person, name)), self.assertRaises(ValueError):
                self.names.call(person, name)
        self.names.call("anna", "Émilie")
        with closing(self.journal._connect()) as db:
            self.assertNotIn("Émilie".encode(), db.execute("SELECT payload FROM person_names").fetchone()[0], "stored encrypted")

    def test_everything_else_is_passed_on(self):
        self.assertIn("Dentist", self.send("GET", HOME + "a.ics", expected=200)[1])
        without = DeviceApi(self.engine, self.keys, People(self.journal), clock=lambda: self.time)
        self.send("GET", PLACES, expected=404, app=without)


# The tests of the base class already run in their own file.
for name in [n for n in dir(base.DeviceAccessTests) if n.startswith("test_")]:
    setattr(WhoseTests, name, None)
del base.DeviceAccessTests

if __name__ == "__main__":
    unittest.main()
