# SPDX-License-Identifier: GPL-3.0-or-later
"""The administrator takes a calendar back in time while the server runs."""
from contextlib import closing
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import sqlite3
import time
import unittest
from unittest.mock import patch
from urllib.parse import quote

spec = importlib.util.spec_from_file_location("back_base", Path(__file__).with_name("test_server.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from services.dav_policy import restore_attempts  # noqa: E402 (path set by base)
from services.dav_policy.dav_observation import _is_item  # noqa: E402
from services.dav_policy.going_back import GoingBack, title  # noqa: E402
from services.dav_policy.server import Site, read_settings  # noqa: E402

HOME, EVENT = base.HOME, base.EVENT
# Names as phones and other calendars make them.
MAIL, WORDS = "7k3@example.com.ics", "Été à la mer (1).ics"


class GoingBackTests(unittest.TestCase):
    for name in ("write", "admin", "start", "send"):
        locals()[name] = getattr(base.ServerTests, name)

    def setUp(self):
        base.ServerTests.setUp(self)
        self.server = self.start()
        for name, words in ((MAIL, "Dentist"), (WORDS, "Beach"), ("c.ics", "Choir"), ("d.ics", "Dinner")):
            self.put(name, words)
        self.before = self.items()
        self.put(MAIL, "Wrong", 204)
        self.first = self.latest()
        self.put(MAIL, "Even more wrong", 204)
        self.send("DELETE", HOME + quote(WORDS), expected=200)
        self.put("new.ics", "Added later")
        self.broken = self.items()

    def put(self, name, words, expected=201):
        self.send("PUT", HOME + quote(name), EVENT.format(name, words).encode(), expected=expected)

    def items(self):
        found = {}
        for name in (MAIL, WORDS, "c.ics", "d.ics", "new.ics"):
            try:
                found[name] = title(self.send("GET", HOME + quote(name), expected=200))
            except AssertionError:
                self.send("GET", HOME + quote(name), expected=404)
        return found

    def latest(self, *more):
        return self.admin("changes", "anna/home", *more)[0]["change"]

    def back(self, *more, code=0):
        return self.admin("go-back", "anna/home", *more, code=code)

    def test_the_whole_calendar_goes_back_and_forth(self):
        shown = self.back("--change", str(self.first))
        self.assertEqual([(w["item"], w["action"], w["title"]) for w in shown["would"]],
                         [(MAIL, "change", "Dentist"), (WORDS, "bring_back", "Beach")])
        self.assertEqual((shown["stays"], shown["unchanged"]), ([{"item": "new.ics", "why": "added_later"}], 2))
        self.assertEqual(self.items(), self.broken)
        done = self.back("--change", str(self.first), "--do", shown["code"])
        self.assertEqual(done["restored"], 2)
        self.assertEqual(self.items(), self.before | {"new.ics": "Added later"})

        undo = self.admin("undo", "anna/home", done["undo"])
        self.assertEqual([(w["item"], w["action"], w["title"]) for w in undo["would"]],
                         [(MAIL, "change", "Even more wrong"), (WORDS, "remove", "Beach")])
        self.admin("undo", "anna/home", done["undo"], "--do", undo["code"])
        self.assertEqual(self.items(), self.broken)

    def test_one_item(self):
        number = str(self.latest("--item", MAIL))
        shown = self.back("--change", number, "--item", MAIL)
        self.assertEqual([(w["item"], w["title"]) for w in shown["would"]], [(MAIL, "Wrong")])
        self.back("--change", number, "--item", MAIL, "--do", shown["code"])
        self.assertEqual(self.items(), self.broken | {MAIL: "Wrong"})
        self.back("--change", number, "--item", "c.ics", code=1)
        self.assertIn("did not change since then", self.said)

    def test_a_code_does_only_what_was_shown(self):
        code = self.back("--change", str(self.first))["code"]
        self.back("--change", str(self.first), "--do", "0" * 12, code=1)
        self.back("--change", str(self.first), "--item", MAIL, "--do", code, code=1)
        self.put("c.ics", "Changed on the phone", 204)
        self.back("--change", str(self.first), "--do", code, code=1)
        self.assertIn("new preview", self.said)
        self.assertEqual(self.items(), self.broken | {"c.ics": "Changed on the phone"})

    def test_a_preview_writes_nothing(self):
        def rows():
            with closing(sqlite3.connect(self.root / "data/history/journal.sqlite")) as db:
                return db.execute("SELECT name, rows FROM journal_totals ORDER BY name").fetchall()
        before = rows()
        self.back("--change", str(self.first))
        self.assertEqual(rows(), before)

    def test_by_time(self):
        with closing(sqlite3.connect(self.root / "data/history/journal.sqlite")) as db, db:
            db.execute("UPDATE kept_since SET at=at-7200")
            db.execute("UPDATE kept_versions SET at=at-3600 WHERE number<?", (self.first,))

        def ago(seconds):
            return datetime.fromtimestamp(time.time() - seconds, timezone.utc).isoformat()
        self.assertEqual(self.back("--at", ago(1800)), self.back("--change", str(self.first)))
        self.assertEqual(self.back("--at", ago(-60)), {"would": [], "stays": [], "nothing_changed_since_then": True})
        # Before anything was there. What came later stays.
        self.assertEqual(self.back("--at", ago(7000))["would"], [])
        self.back("--at", ago(7300), code=1)
        self.assertIn("does not go back that far", self.said)
        for wrong in (["--at", "2026-12-24T18:00"], ["--at", "yesterday"]):
            self.back(*wrong, code=2)
        self.back(code=1)
        self.back("--at", ago(1), "--change", "1", code=1)

    def test_only_as_far_as_the_history_is_complete(self):
        site = Site(read_settings(self.settings))
        with closing(site.journal._connect()) as db, db:
            site.history._delete(db, "number=?", (self.first,))
        self.back("--change", str(self.first - 1), code=1)
        self.assertIn("does not go back that far", self.said)
        self.back("--change", str(self.first + 1))
        self.back("--change", "999", code=1)
        self.admin("add", "calendar", "anna/other", "Other")
        self.admin("go-back", "anna/other", "--change", str(self.first + 1), code=1)
        self.assertIn("no such change", self.said)

    def test_a_crash_is_settled_first(self):
        site = Site(read_settings(self.settings))

        class Crash(BaseException):
            pass
        with GoingBack(site, now=1) as back:
            code = back.go("anna", "home", self.first)["code"]
            request = back._request

            def dies(method, *arguments, **options):
                answer = request(method, *arguments, **options)
                if method == "POST":
                    raise Crash
                return answer
            with patch.object(back, "_request", dies), self.assertRaises(Crash):
                back.go("anna", "home", self.first, code=code)
        self.assertEqual(len(restore_attempts.open_attempts(site.journal, account="anna", collection="home")), 1)
        self.assertEqual(self.back("--change", str(self.first))["would"], [])
        self.assertEqual(restore_attempts.open_attempts(site.journal, account="anna", collection="home"), ())

    def test_phones_notice(self):
        ask = "<propfind xmlns='DAV:'><prop><sync-token/></prop></propfind>"
        report = "<sync-collection xmlns='DAV:'><sync-token>{}</sync-token><prop><getetag/></prop></sync-collection>"
        token = self.send("PROPFIND", HOME, ask, expected=207, Depth="0").split("sync-token>")[1].split("<")[0]
        code = self.back("--change", str(self.first))["code"]
        self.back("--change", str(self.first), "--do", code)
        changed = self.send("REPORT", HOME, report.format(token), expected=207)
        self.assertIn(quote(MAIL), changed)
        self.assertIn(quote(WORDS), changed)
        self.assertNotIn("c.ics", changed)

    def test_nothing_private_in_the_log(self):
        self.back("--change", str(self.first), "--do", self.back("--change", str(self.first))["code"])
        for private in ("anna", "Dentist", "example.com"):
            self.assertNotIn(private, self.said)

    def test_names(self):
        for name in (MAIL, WORDS, "x" * 255):
            self.assertTrue(_is_item(name))
        for name in ("", ".ics", "..", "a/b.ics", "a.ics~", "a\nb.ics", "x" * 256, "é" * 128, None):
            self.assertFalse(_is_item(name), name)

    def test_titles(self):
        self.assertEqual(title("BEGIN:VCARD\r\nFN;X=1:Dr. A\\, B\r\n C\r\nEND:VCARD\r\n"), "Dr. A, BC")
        self.assertIsNone(title("BEGIN:VCARD\r\nEND:VCARD\r\n"))


if __name__ == "__main__":
    unittest.main()
