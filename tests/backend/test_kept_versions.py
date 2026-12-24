# SPDX-License-Identifier: GPL-3.0-or-later
"""The old version of every change is kept, or the change does not happen."""
from contextlib import closing
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("kept_base", Path(__file__).with_name("test_device_access.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from radicale.storage import multifilesystem  # noqa: E402

from services.dav_policy import kept_versions  # noqa: E402 (path set by base)
from services.dav_policy.kept_versions import DAY, KeptVersions  # noqa: E402

HOME, PRIVATE, event = base.HOME, base.PRIVATE, base.event


class KeptVersionTests(unittest.TestCase):
    for name in ("grant", "withdraw", "send", "body", "restore", "request"):
        locals()[name] = getattr(base.DeviceAccessTests, name)

    def setUp(self):
        base.DeviceAccessTests.setUp(self)
        self.history = self.engine._storage.kept_versions

    def put(self, name, title, expected=204):
        return self.send("PUT", f"{HOME}{name}.ics", event(name, title), expected=expected)[0].get("ETag")

    def changes(self, collection="home"):
        return [(c["item"], c["what"]) for c in reversed(self.history.list("anna", collection))]

    def old(self, number=0, collection="home"):
        """What the change before that many changes replaced."""
        change = self.history.list("anna", collection)[number]
        return self.journal.recover("anna", collection, change["item"], change["old_version"]).decode()

    def test_every_change_keeps_the_old_version(self):
        first = self.body()
        self.put("a", "Second")
        self.assertEqual(self.old(), first)
        second = self.body()
        self.put("a", "Second")
        self.send("DELETE", HOME + "a.ics", expected=200)
        self.assertEqual(self.old(), second)
        self.assertEqual(self.changes(), [("a.ics", "new"), ("a.ics", "changed"), ("a.ics", "deleted")])
        self.assertIsNone(self.history.list("anna", "home")[2]["old_version"])

    def test_moving_keeps_both_items(self):
        self.put("b", "Moved", 201)
        moved, replaced = self.body(HOME + "b.ics"), "Replaced"
        self.send("MOVE", HOME + "b.ics", expected=201, HTTP_DESTINATION="http://127.0.0.1" + PRIVATE + "b.ics")
        self.assertEqual((self.changes()[-1], self.old()), (("b.ics", "deleted"), moved))
        self.assertEqual(self.changes("private"), [("b.ics", "new")])
        self.put("b", replaced, 201)
        there = self.body(PRIVATE + "b.ics")
        self.send("MOVE", HOME + "b.ics", expected=204, HTTP_OVERWRITE="T",
                  HTTP_DESTINATION="http://127.0.0.1" + PRIVATE + "b.ics")
        self.assertEqual(self.changes("private")[-1], ("b.ics", "changed"))
        self.assertEqual(self.old(collection="private"), there)

    def test_refused_requests_keep_nothing(self):
        before = self.changes()
        self.send("PUT", HOME + "a.ics", event("a", "x"), expected=403, who=("anna", "watch"))
        self.send("PUT", HOME + "a.ics", event("a", "x"), expected=412, HTTP_IF_MATCH='"other"')
        self.send("DELETE", HOME + "a.ics", expected=412, HTTP_IF_MATCH='"other"')
        self.send("DELETE", HOME + "none.ics", expected=404)
        self.assertEqual(self.changes(), before)

    def assertNothingChanges(self):
        before, kept = self.body(), self.changes()
        with self.assertLogs("goreecloud.dav", "ERROR") as log:
            self.put("a", "x", 507)
            self.put("new", "x", 507)
            self.send("DELETE", HOME + "a.ics", expected=507)
            self.send("MOVE", HOME + "a.ics", expected=507, HTTP_DESTINATION="http://127.0.0.1" + PRIVATE + "a.ics")
        self.assertNotIn("a.ics", "".join(log.output))
        self.send("GET", HOME + "new.ics", expected=404)
        self.assertEqual((self.body(), self.changes()), (before, kept))

    def test_no_change_when_the_old_version_cannot_be_kept(self):
        with patch.object(kept_versions, "MAX_BYTES", -1):
            self.assertNothingChanges()
        with patch.object(kept_versions, "MAX_ROWS", 1):
            self.assertNothingChanges()
        with patch.object(self.journal, "max_stored_bytes", 1):
            self.assertNothingChanges()
        with closing(self.journal._connect()) as db, db:
            db.execute("ALTER TABLE kept_versions RENAME TO gone")
        self.put("a", "x", 507)
        with closing(self.journal._connect()) as db, db:
            db.execute("ALTER TABLE gone RENAME TO kept_versions")
        self.put("a", "x")

    def test_kept_before_the_item_is_touched(self):
        """As when the server is killed at the worst moment."""
        first = self.body()
        for method, body in (("upload", event("a", "x")), ("delete", None)):
            def killed(*_):
                self.assertEqual(self.old(), first)
                raise SystemExit
            with patch.object(multifilesystem.Collection, method, killed), self.assertRaises(SystemExit):
                self.send("PUT" if body else "DELETE", HOME + "a.ics", body or "", expected=500)
            self.assertEqual(self.body(), first)

        def moved(*_):
            self.assertEqual(self.old(1), first)
            raise SystemExit
        with patch.object(multifilesystem.Storage, "move", moved), self.assertRaises(SystemExit):
            self.send("MOVE", HOME + "a.ics", expected=500, HTTP_DESTINATION="http://127.0.0.1" + HOME + "z.ics")
        self.assertEqual(self.body(), first)

    def test_old_versions_end(self):
        self.put("a", "Second")
        change = self.history.list("anna", "home")[0]
        self.time += 365 * DAY
        self.history.end_old()
        self.assertEqual(len(self.changes()), 2)
        self.time += 1
        self.history.end_old()
        self.assertEqual(self.changes(), [])
        with self.assertRaises(KeyError):
            self.journal.recover("anna", "home", "a.ics", change["old_version"])

    def test_old_versions_end_with_the_next_change(self):
        history = KeptVersions(self.journal, days=2, clock=lambda: self.time)
        self.time += 2 * DAY + 1
        history.keep([("/anna/home/", "b.ics", None, "new")])
        self.assertEqual(self.changes(), [("b.ics", "new")])

    def test_space_takes_the_oldest_but_nothing_recent(self):
        with patch.object(kept_versions, "MAX_ROWS", 3):
            self.time += DAY
            for number in range(2):
                self.history.keep([("/anna/home/", f"{number}.ics", None, "new")])
            self.time += 29 * DAY
            with self.assertRaises(kept_versions.NotKept):
                self.history.keep([("/anna/home/", "late.ics", None, "new")])
            self.time += 1
            self.history.keep([("/anna/home/", "late.ics", None, "new")])
        self.assertEqual(self.changes(), [("0.ics", "new"), ("1.ics", "new"), ("late.ics", "new")])

    def test_contents_are_encrypted_and_bound_to_their_place(self):
        self.put("a", "Second")
        raw = b"".join(file.read_bytes() for file in self.root.glob("journal.sqlite*"))
        self.assertNotIn(b"Dentist", raw)
        change = self.history.list("anna", "home")[0]
        with closing(self.journal._connect()) as db, db:
            db.execute("UPDATE kept_versions SET resource='b.ics' WHERE what='changed'")
        with self.assertRaises(ValueError):
            self.journal.recover("anna", "home", "b.ics", change["old_version"])

    def test_a_restored_collection_keeps_what_it_replaces(self):
        original = self.body()
        self.assertEqual(self.restore(("anna", "phone")).status, "restored")
        self.assertEqual(self.changes(), [("a.ics", "new"), ("a.ics", "changed"), ("a.ics", "changed")])
        self.assertEqual(self.body(), original)
        self.assertIn("Changed for anna", self.old())
        self.assertEqual(self.old(1), original)
        # The restore has both versions already. They are not stored twice.
        with closing(self.journal._connect()) as db:
            self.assertEqual(db.execute("SELECT sum(length(payload)) FROM kept_versions").fetchone(), (0,))

    def test_whole_collections_stay(self):
        """No app may ask for this. If one could, nothing would be lost silently."""
        with self.engine._storage.acquire_lock("w", "anna"):
            collection = next(iter(self.engine._storage.discover(HOME)))
            for action in (collection.delete, lambda: self.engine._storage.move_collection(collection, "/anna/x/"),
                           lambda: self.engine._storage.create_collection(HOME, [], {})):
                with self.assertRaises(kept_versions.NotKept):
                    action()
        self.assertIn("Dentist", self.body())


if __name__ == "__main__":
    unittest.main()
