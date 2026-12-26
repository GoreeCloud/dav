# SPDX-License-Identifier: GPL-3.0-or-later
"""Ben finds Anna's calendar among his own, exactly as long as he may read it.

The people and permissions are those of test_device_access: Ben may read and
write Anna's "home", but not delete in it, and knows nothing of "private".
"""
import importlib.util
from pathlib import Path
import unittest
from xml.etree import ElementTree

spec = importlib.util.spec_from_file_location("shared_base", Path(__file__).with_name("test_device_access.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

HOME, PRIVATE, PERSON, READ, FULL, event = base.HOME, base.PRIVATE, base.PERSON, base.READ, base.FULL, base.event
SEEN = "/ben/anna~home/"
BEN, ANNA, CLEO = ("ben", "phone"), ("anna", "phone"), ("cleo", "phone")
D, C = "{DAV:}", "{urn:ietf:params:xml:ns:caldav}"
XML = dict(mime="application/xml", expected=207)
MULTIGET = ('<C:calendar-multiget xmlns="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav"><prop><getetag/><C:calendar-data/></prop>'
            '<href>{}</href></C:calendar-multiget>')
SYNC = '<sync-collection xmlns="DAV:"><sync-token>{}</sync-token><sync-level>1</sync-level><prop><getetag/></prop></sync-collection>'
RENAME = "<propertyupdate xmlns='DAV:'><set><prop><displayname>x</displayname></prop></set></propertyupdate>"


class SharedWithMeTests(base.DeviceAccessTests):
    def places(self, who=BEN):
        """What a calendar app sees in its person's folder: address, name and rights."""
        _, body = self.send("PROPFIND", f"/{who[0]}/", '<propfind xmlns="DAV:"><prop><resourcetype/><displayname/><current-user-privilege-set/>'
                            '</prop></propfind>', who=who, HTTP_DEPTH="1", **XML)
        return {r.findtext(D + "href"): (r.findtext(f".//{D}displayname"), {p[0].tag.removeprefix(D) for p in r.iter(D + "privilege")})
                for r in ElementTree.fromstring(body) if r.find(f".//{C}calendar") is not None}

    def report(self, path, body, who=BEN):
        return ElementTree.fromstring(self.send("REPORT", path, body, who=who, **XML)[1])

    def test_a_shared_calendar_is_among_ones_own(self):
        self.assertEqual({path: name for path, (name, _) in self.places().items()}, {SEEN: "Home"})
        rights = self.places()[SEEN][1]
        self.assertIn("write-content", rights)
        self.assertFalse(rights & {"write", "write-properties", "all"}, "a guest does not rename it")
        # Its owner sees it once, and somebody without permission not at all.
        self.assertEqual(set(self.places(ANNA)), {HOME, PRIVATE})
        self.assertEqual(set(self.places(CLEO)), {"/cleo/home/"})

    def test_everything_a_calendar_app_does_works_there(self):
        self.assertIn("Dentist", self.send("GET", SEEN + "a.ics", who=BEN, expected=200)[1])
        self.assertEqual(self.listed(SEEN, BEN), {SEEN, SEEN + "a.ics"})
        self.assertEqual(self.listed(SEEN.rstrip("/"), BEN), {SEEN, SEEN + "a.ics"})
        found = self.report(SEEN, SYNC.format(""))
        self.assertEqual([r.findtext(D + "href") for r in found.iter(D + "response")], [SEEN + "a.ics"])
        self.send("PUT", SEEN + "b.ics", event("b", "New from Ben"), who=BEN, expected=201)
        self.send("PUT", SEEN + "a.ics", event("a", "By Ben"), who=BEN, expected=204)
        changed = self.report(SEEN, SYNC.format(found.findtext(D + "sync-token")))
        self.assertEqual({r.findtext(D + "href") for r in changed.iter(D + "response")}, {SEEN + "a.ics", SEEN + "b.ics"})
        got = self.report(SEEN, MULTIGET.format(SEEN + "b.ics"))
        self.assertEqual([r.findtext(D + "href") for r in got.iter(D + "response")], [SEEN + "b.ics"])
        self.assertIn("New from Ben", got.findtext(f".//{C}calendar-data"))
        # Anna has the same entries, and the history names the real place.
        self.assertIn("By Ben", self.body())
        self.assertIn("New from Ben", self.body(HOME + "b.ics"))
        with self.journal._connect() as db:
            self.assertEqual({tuple(r) for r in db.execute("SELECT DISTINCT account,collection FROM kept_versions")}, {("anna", "home")})

    def test_permissions_are_those_of_the_real_place(self):
        moved = dict(who=BEN, HTTP_DESTINATION="http://127.0.0.1" + SEEN + "c.ics")
        self.send("DELETE", SEEN + "a.ics", who=BEN, expected=403)
        self.send("MOVE", SEEN + "a.ics", expected=403, **moved)
        self.withdraw("anna", "home", "ben", PERSON)
        self.assertEqual(self.places(), {})
        self.store.set_grant("anna", "home", self.store.current("anna", "home").revision,
                             base.Grant("ben", PERSON, frozenset(("read", "write", "delete")), 9000))
        self.send("MOVE", SEEN + "a.ics", expected=201, **moved)
        self.assertEqual(self.listed(HOME, ANNA), {HOME, HOME + "c.ics"})
        self.assertIn(SEEN + "c.ics", self.send("DELETE", SEEN + "c.ics", who=BEN, expected=200)[1])
        self.assertEqual(self.listed(HOME, ANNA), {HOME})

    def test_it_is_gone_with_the_permission(self):
        self.assertIn(SEEN, self.places())
        self.withdraw("anna", "home", "ben", PERSON)
        self.assertEqual(self.places(), {})
        for method in ("GET", "PUT", "DELETE", "PROPFIND", "REPORT"):
            self.send(method, SEEN + "a.ics", event("a", "x") if method == "PUT" else "", who=BEN, expected=403)
        self.assertIn("Dentist", self.body())

    def test_it_ends_when_the_time_is_over(self):
        self.store.set_grant("anna", "home", self.store.current("anna", "home").revision, base.Grant("ben", PERSON, frozenset(("read",)), 2000))
        self.assertEqual(self.places()[SEEN][1] & {"write-content"}, set())
        self.send("PUT", SEEN + "a.ics", event("a", "x"), who=BEN, expected=403)
        self.time = 2000
        self.assertEqual(self.places(), {})
        self.send("GET", SEEN + "a.ics", who=BEN, expected=403)

    def test_a_device_never_has_more_than_its_key_and_its_own_limits(self):
        self.issued["ben", "watch"], self.passwords["ben", "watch"] = self.keys.issue(actor="ben", device="watch", actions=READ, now=1000, expires_at=9000)
        watch = ("ben", "watch")
        self.assertNotIn("write-content", self.places(watch)[SEEN][1])
        self.send("PUT", SEEN + "a.ics", event("a", "x"), who=watch, expected=403)
        self.grant("anna", "home", "ben", "watch", "read")
        self.withdraw("anna", "home", "ben", "watch")
        self.assertEqual(self.places(watch), {})
        self.assertIn(SEEN, self.places(), "the phone still sees it")

    def test_nobody_gets_in_through_the_other_name(self):
        self.send("PUT", PRIVATE + "p.ics", event("p", "Secret"), expected=201)
        for who, path in ((BEN, "/ben/anna~private/p.ics"), (CLEO, SEEN + "a.ics"), (CLEO, "/cleo/anna~home/a.ics"), (BEN, "/cleo/anna~home/a.ics"), (BEN, "/anna/ben~home/a.ics"),
                          (BEN, "/ben/anna~home~/a.ics"), (BEN, "/ben/~home/a.ics"), (BEN, "/ben/anna~/a.ics"), (BEN, "/ben/anna~home/x/a.ics"),
                          (BEN, "/ben/cleo~home/"), (BEN, "/ben/anna~nothing/"), (ANNA, "/anna/anna~home/a.ics")):
            for method in ("GET", "PROPFIND", "PUT", "DELETE"):
                text = self.send(method, path, event("a", "x") if method == "PUT" else "", who=who, expected=(403, 404, 405))[1]
                self.assertNotIn("SUMMARY", text)
        self.send("PROPFIND", "/ben/", who=None, expected=401, HTTP_DEPTH="1")
        self.send("GET", SEEN + "a.ics", who=None, expected=401)
        self.assertIn("Dentist", self.body())

    def test_a_guest_changes_nothing_but_the_entries(self):
        self.send("PROPPATCH", SEEN, RENAME, who=BEN, mime="application/xml", expected=403)
        self.send("DELETE", SEEN, who=BEN, expected=403)
        self.send("MKCALENDAR", "/ben/anna~home/", who=BEN, expected=(403, 409))
        self.send("MKCOL", "/ben/anna~other/", who=BEN, expected=403)
        self.send("MOVE", SEEN, who=BEN, expected=403, HTTP_DESTINATION="http://127.0.0.1/ben/mine/")
        self.send("POST", "/.sharing/v1/map/create", "{}", who=BEN, mime="application/json", expected=405)
        self.assertEqual(self.places()[SEEN][0], "Home")

    def test_copying_between_two_calendars_of_others_needs_both(self):
        self.store.create("anna", "club")
        self.engine.create_collection("anna", "club", "VCALENDAR", "Club")
        self.grant("anna", "club", "ben", PERSON, "read", "write", "delete")
        self.assertEqual(set(self.places()), {SEEN, "/ben/anna~club/"})
        self.send("PUT", "/ben/anna~club/k.ics", event("k", "Match"), who=BEN, expected=201)
        self.send("MOVE", "/ben/anna~club/k.ics", who=BEN, expected=403, HTTP_DESTINATION="http://127.0.0.1/ben/cleo~home/k.ics")
        self.send("MOVE", "/ben/anna~club/k.ics", who=BEN, expected=201, HTTP_DESTINATION="http://127.0.0.1" + SEEN + "k.ics")
        self.assertIn("Match", self.body(HOME + "k.ics"))

    def test_an_unclear_policy_shows_nothing_and_breaks_nothing(self):
        broken = self.store.collections
        self.store.collections = lambda: (_ for _ in ()).throw(OSError("busy"))
        self.assertEqual(self.places(), {})
        self.assertEqual(set(self.places(ANNA)), {HOME, PRIVATE})
        self.store.collections = broken
        self.assertIn(SEEN, self.places())


# The tests of the base class already run in their own file.
for name in [n for n in dir(base.DeviceAccessTests) if n.startswith("test_")]:
    setattr(SharedWithMeTests, name, None)
del base.DeviceAccessTests

if __name__ == "__main__":
    unittest.main()
