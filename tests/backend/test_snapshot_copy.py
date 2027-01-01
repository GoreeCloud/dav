# SPDX-License-Identifier: GPL-3.0-or-later
"""Copy a running server, lose it, and bring everything back from the copy."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("copy_base", Path(__file__).with_name("test_server.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from services.dav_policy import snapshot_copy  # noqa: E402 (path set by base)
from services.dav_policy.dav_observation import capture_observed  # noqa: E402
from services.dav_policy.observation_history import record_observation  # noqa: E402
from services.dav_policy.server import Site, read_key, read_settings  # noqa: E402

HOME, EVENT = base.HOME, base.EVENT
SCOPE = dict(account="anna", collection="home")
SYNC = ("<sync-collection xmlns='DAV:'><sync-token>{0}</sync-token><prop><getetag/></prop></sync-collection>")


class CopyTests(unittest.TestCase):
    for name in ("write", "admin", "start", "send"):
        locals()[name] = getattr(base.ServerTests, name)

    def setUp(self):
        base.ServerTests.setUp(self)
        self.copy = self.root / "copy"

    def put(self, name, title, expected=201):
        self.send("PUT", f"{HOME}{name}.ics", EVENT.format(name, title), expected=expected)

    def site(self):
        return Site(read_settings(self.settings))

    def keep_a_version(self):
        def request(method, path, body="", *, expected, mime="application/xml", **headers):
            text = self.send(method, path, body, expected=expected, Content_Type=mime,
                             **{k.removeprefix("HTTP_"): v for k, v in headers.items()})
            return self.headers, text
        return record_observation(self.site().journal, capture_observed(request, **SCOPE), **SCOPE)

    def lose_everything_but_the_key(self):
        shutil.rmtree(self.root / "data")

    def test_everything_comes_back(self):
        server = self.start()
        self.put("a", "First version")
        receipt = self.keep_a_version()
        self.put("a", "Second version", expected=204)
        withdrawn = self.admin("add-device", "anna", "old", "full")
        self.admin("withdraw-device", withdrawn["id"])
        token = self.send("REPORT", HOME, SYNC.format(""), expected=207).split("sync-token>")[1].split("<")[0]
        made = self.admin("copy", str(self.copy))
        self.assertEqual(self.admin("check-copy", str(self.copy)), made)
        self.put("b", "After the copy")
        server.kill()
        server.wait()
        self.lose_everything_but_the_key()
        back = self.admin("restore-copy", str(self.copy))
        self.assertEqual({d["name"]: d["active"] for d in back["look_at_these_devices"]}, {"phone": True, "old": False})
        self.start()
        self.assertIn("Second version", self.send("GET", HOME + "a.ics", expected=200))
        self.send("GET", HOME + "b.ics", expected=404)
        self.send("GET", HOME, expected=401, password=withdrawn["password"])
        journal = self.site().journal
        kept = [r for r in self.receipt(journal, receipt)["resources"]]
        self.assertIn(b"First version", journal.recover("anna", "home", "a.ics", kept[0]["revision"]))
        # A phone goes on from where it was, without loading everything again.
        self.assertNotIn("a.ics", self.send("REPORT", HOME, SYNC.format(token), expected=207))
        self.put("c", "New life")

    @staticmethod
    def receipt(journal, receipt):
        from services.dav_policy.observation_history import verify_observation_receipt
        return verify_observation_receipt(journal, receipt_id=receipt, **SCOPE)

    def test_changes_during_the_copy_do_not_tear_it(self):
        """Each round writes two events with the same title, one after the other."""
        self.start()
        self.put("a", "Round 0")
        self.put("b", "Round 0")
        stop, failed = threading.Event(), []

        def edit():
            number = 0
            try:
                while not stop.is_set():
                    number += 1
                    self.put("a", f"Round {number}", expected=204)
                    self.put("b", f"Round {number}", expected=204)
            except AssertionError as problem:
                failed.append(problem)
        editor = threading.Thread(target=edit)
        editor.start()
        try:
            for i in range(4):
                self.admin("copy", str(self.root / f"copy{i}"))
        finally:
            stop.set()
            editor.join()
        self.assertEqual(failed, [])
        seen = set()
        for i in range(4):
            self.admin("check-copy", str(self.root / f"copy{i}"))
            rounds = [int(next(line for line in next((self.root / f"copy{i}/store").rglob(name)).read_text().splitlines()
                               if line.startswith("SUMMARY")).split()[1]) for name in ("a.ics", "b.ics")]
            self.assertIn(rounds[0] - rounds[1], (0, 1), rounds)
            seen.add(rounds[0])
        self.assertGreater(len(seen), 1)

    def test_waits_for_a_change_that_is_being_written(self):
        site, writer = self.site(), self.site()
        with writer.engine._storage.acquire_lock("w"):
            copying = threading.Thread(target=snapshot_copy.make, args=(site, self.copy), kwargs={"now": 1})
            copying.start()
            copying.join(1)
            self.assertTrue(copying.is_alive())
        copying.join(30)
        self.assertTrue(self.copy.exists())

    def test_no_secret_key_and_nothing_readable_by_others(self):
        self.admin("copy", str(self.copy))
        key = (self.root / "journal.key").read_bytes()
        for path in (self.copy, *self.copy.rglob("*")):
            self.assertEqual(path.stat().st_mode & 0o077, 0, path)
            self.assertFalse(path.is_file() and key in path.read_bytes())
            self.assertFalse(path.name.startswith(".Radicale.tmp-") or path.name == ".Radicale.lock")
        self.assertEqual([p.name for p in (self.root / "data").iterdir() if p.name.startswith(".copying")], [])

    def test_damaged_copies_are_refused(self):
        self.start()
        self.put("a", "Dentist")
        self.admin("copy", str(self.copy))
        item = next(p for p in (self.copy / "store").rglob("a.ics") if ".Radicale.cache" not in p.parts)

        def changed(text):
            manifest = json.loads((self.copy / "manifest.json").read_text())
            return (self.copy / "manifest.json").write_text(json.dumps(manifest | text))
        (self.root / "outside").mkdir()
        for number, damage in enumerate((
                lambda: item.write_text("x"), item.unlink, lambda: item.with_name("extra.ics").write_text("x"),
                lambda: item.with_name("link.ics").symlink_to("/etc/passwd"),
                # No file is new or changed here, but restoring would follow the link.
                lambda: item.with_name("more").symlink_to(self.root / "outside", target_is_directory=True),
                lambda: os.mkfifo(item.with_name("pipe")),
                lambda: (self.copy / "manifest.json").unlink(), lambda: (self.copy / "manifest.json").write_text("{"),
                lambda: changed({"version": 2}), lambda: changed({"files": []}))):
            whole = self.root / f"whole{number}"
            shutil.copytree(self.copy, whole)
            damage()
            for command in ("check-copy", "restore-copy"):
                self.admin(command, str(self.copy), code=1)
                self.assertNotIn("Traceback", self.said)
            shutil.rmtree(self.copy)
            os.rename(whole, self.copy)
        self.admin("check-copy", str(self.copy))

    def test_needs_the_right_key(self):
        self.admin("copy", str(self.copy))
        key = self.root / "journal.key"
        key.write_bytes(bytes(32))
        self.admin("check-copy", str(self.copy), code=1)
        self.assertIn("does not open with this key", self.said)
        self.lose_everything_but_the_key()
        self.admin("restore-copy", str(self.copy), code=1)
        self.assertFalse((self.root / "data").exists())

    def test_never_replaces_anything(self):
        self.admin("copy", str(self.copy))
        before = {p: p.stat().st_mtime_ns for p in self.copy.rglob("*")}
        self.admin("copy", str(self.copy), code=1)
        self.admin("restore-copy", str(self.copy), code=1)
        self.assertIn("not empty", self.said)
        self.admin("copy", str(self.root / "data/copy"), code=1)
        self.admin("copy", str(self.root / "data/store/copy"), code=1)
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.copy.rglob("*")}, before)
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if "unfinished" in p.name), [])

    def test_a_failed_copy_leaves_nothing_that_looks_complete(self):
        site = self.site()
        with patch.object(snapshot_copy, "_flush", side_effect=OSError("disk full")), self.assertRaises(OSError):
            snapshot_copy.make(site, self.copy, now=1)
        self.assertEqual({p.name for p in self.root.iterdir()}, {"data", "journal.key", "dav.toml"})
        # What a killed run leaves behind goes away with the next one.
        (self.root / "data/.copying-dead").mkdir()
        snapshot_copy.make(site, self.copy, now=1)
        self.assertFalse((self.root / "data/.copying-dead").exists())

    def test_damaged_history_is_noticed(self):
        self.admin("copy", str(self.copy))
        journal = self.copy / "journal.sqlite"
        raw = bytearray(journal.read_bytes())
        with sqlite3.connect(journal) as db:
            page = db.execute("SELECT rootpage FROM sqlite_master WHERE name='device_keys'").fetchone()[0]
            size = db.execute("PRAGMA page_size").fetchone()[0]
        raw[(page - 1) * size:page * size] = b"\xff" * size
        journal.write_bytes(raw)
        manifest = json.loads((self.copy / "manifest.json").read_text())
        manifest["files"]["journal.sqlite"] = snapshot_copy._checksum(journal)
        (self.copy / "manifest.json").write_text(json.dumps(manifest))
        with self.assertRaises(snapshot_copy.BadCopy):
            snapshot_copy.check(self.copy, read_key(self.root / "journal.key"))

    def test_remove_person(self):
        self.start()
        self.admin("link", "anna", "https://id.example/realms/family", "person-1")
        self.admin("add-device", "anna", "tablet", "read")
        self.admin("add-device", "ben", "phone", "read")
        self.assertEqual(self.admin("remove-person", "anna"), {"withdrawn_devices": 2, "unlinked": True})
        self.send("GET", HOME, expected=401)
        self.assertEqual({d["person"]: d["active"] for d in self.admin("devices")}, {"anna": False, "ben": True})
        self.assertEqual(self.admin("remove-person", "anna"), {"withdrawn_devices": 0, "unlinked": False})

    def test_somebody_waits_comes_in_goes_and_comes_back(self):
        """The same with the tool, also from a copy of everything."""
        issuer, site = "https://id.example/realms/family", self.site()
        for number, name in ((7, "dora"), (8, "emil")):
            self.assertTrue(site.people.knock(issuer, f"person-{number}", name, now=int(time.time())))
        dora, emil = (w["id"] for w in sorted(self.admin("waiting"), key=lambda w: w["username"]))
        self.admin("let-in", dora, "anna", "Dora", code=1)
        self.assertIn("account_in_use", self.said)
        self.assertEqual(self.admin("let-in", dora, "dora", "Dora"), {"person": "dora", "new": True})
        self.assertEqual(self.admin("turn-away", emil), {"turned_away": True})
        self.admin("turn-away", emil, code=1)
        self.assertEqual(self.admin("waiting"), [])
        self.admin("allow", "dora", "anna/home", "read")
        self.assertEqual(self.admin("remove-person", "dora"), {"withdrawn_devices": 0, "unlinked": True})
        self.assertTrue(all(g.revoked for g in site.policies.current("anna", "home").grants if g.actor == "dora"), "the access ends too")
        self.admin("copy", str(self.copy))
        self.lose_everything_but_the_key()
        self.admin("restore-copy", str(self.copy))
        self.site().people.knock(issuer, "person-7", "dora", now=int(time.time()))
        found, = self.admin("waiting")
        self.assertEqual(found["account"], "dora")
        self.assertEqual(self.admin("let-in", found["id"], "dora", "Dora"), {"person": "dora", "new": False})


if __name__ == "__main__":
    unittest.main()
