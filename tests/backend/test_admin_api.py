# SPDX-License-Identifier: GPL-3.0-or-later
"""The administrator manages DAV over HTTP: what works, and above all what is refused. Made-up people only."""
from base64 import b64encode
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from identity_stand_in import NOW, Identity  # noqa: E402

from services.dav_policy import admin  # noqa: E402
from services.dav_policy.admin_api import PATH, AdminApi  # noqa: E402
from services.dav_policy.device_api import DeviceApi  # noqa: E402
from services.dav_policy.device_keys import FULL  # noqa: E402
from services.dav_policy.going_back import facts  # noqa: E402
from services.dav_policy.identity_tokens import ClientKey, IdentityVerifier  # noqa: E402
from services.dav_policy.management import Management  # noqa: E402
from services.dav_policy.privacy import PERSON, Grant  # noqa: E402
from services.dav_policy.server import BadSettings, Site, read_settings  # noqa: E402
from services.dav_policy.write_fence import WriteFence  # noqa: E402

DAY = 86400
YEAR = NOW + 365 * DAY


def event(uid, title, start="20270112T100000Z"):
    return (f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//made up//EN\r\nBEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20270101T000000Z\r\n"
            f"DTSTART:{start}\r\nSUMMARY:{title}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


class AdminApiTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        settings = {"data": str(root / "data"), "key_file": str(root / "journal.key"), "history": {"days": 365}, "identity": None}
        admin.prepare(settings)
        self.now, self.log = NOW, []
        self.site = site = Site(settings)
        site.history._clock = lambda: self.now
        with site.journal._connect() as db:
            db.execute("UPDATE kept_since SET at=?", (NOW - 40 * DAY,))
        db.close()
        private = ec.generate_private_key(ec.SECP256R1())
        key = ClientKey(private)
        key.public_key = private.public_key()
        self.identity = Identity(root, key)
        self.addCleanup(self.identity.close)
        verifier = IdentityVerifier(issuer=self.identity.issuer, audience="dav-api", key=key, clients={"dav-admin", "dav-connect-android"},
                                    context=self.identity.trust, clock=lambda: self.now)
        fence = WriteFence(site.engine, site.journal)
        self.addCleanup(fence.close)
        self.inner = DeviceApi(fence, site.keys, site.people, verifier, whose=site.whose, clock=lambda: self.now, log=self.log.append)
        self.app = AdminApi(self.inner, Management(site), site.people, verifier, ["anna"], clock=lambda: self.now, log=self.log.append)
        self.words = {}
        for number, person in enumerate(("anna", "ben", "cleo"), 1):
            site.people.link(self.identity.issuer, f"person-{number}", person)
            _, self.words[person] = site.keys.issue(actor=person, device="phone", actions=FULL, now=NOW - DAY, expires_at=NOW + 90 * DAY)
            site.engine.create_collection(person, "home", "VCALENDAR", f"{person.title()} at home")
            site.policies.create(person, "home")
            site.policies.set_grant(person, "home", "1", Grant(person, PERSON, FULL, NOW + 3000 * DAY))

    def ask(self, method, path, body=None, *, expected=200, token=None, **environ):
        raw = b"" if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
        environ = {"REQUEST_METHOD": method, "PATH_INFO": path if path.startswith("/") else PATH + path, "CONTENT_LENGTH": str(len(raw)),
                   "CONTENT_TYPE": "application/json", "wsgi.input": io.BytesIO(raw), "HTTP_DEPTH": "0",
                   "HTTP_AUTHORIZATION": "Bearer " + (self.token() if token is None else token)} | environ
        setup_testing_defaults(environ)
        answer = {}
        text = b"".join(self.app(environ, lambda status, headers, _=None: answer.update(code=int(status[:3]), headers=dict(headers)))).decode()
        self.assertEqual(answer["code"], expected, text)
        self.headers = answer["headers"]
        return json.loads(text) if self.headers.get("Content-Type") == "application/json" else text

    def token(self, **changes):
        return self.identity.token(**({"scope": "openid dav.server.manage", "iat": self.now - 10, "exp": self.now + 290, "auth_time": self.now - 60} | changes))

    def basic(self, person):
        return "Basic " + b64encode(f"{person}:{self.words[person]}".encode()).decode()

    def phone(self, person, method, path, body=None, expected=200):
        return self.ask(method, path, None if body is None else body.encode(), expected=expected, HTTP_AUTHORIZATION=self.basic(person),
                        CONTENT_TYPE="text/calendar")

    def place(self, owner="anna", name="home"):
        return next(p for p in self.ask("GET", "overview")["places"] if (p["owner"], p["place"]) == (owner, name))

    def allow(self, person, may, /, expected=200, **changes):
        wanted = {"owner": "anna", "place": "home", "person": person, "may": may, "until": YEAR, "revision": self.place()["revision"]} | changes
        return self.ask("PUT", "access", wanted, expected=expected)

    # Who gets in

    def test_three_things_are_needed_and_each_one_counts(self):
        every = [("GET", "overview", None), ("PUT", "access", {}), ("POST", "places", {}), ("PATCH", "places/anna/home", {"title": "x"}),
                 ("GET", "history/anna/home/7", None), ("POST", "go-back", {}), ("POST", "undo", {}), ("GET", "people/ben", None),
                 ("PATCH", "people/ben", {"name": "x"}), ("DELETE", "people/ben", None), ("DELETE", "people/ben/devices/" + "0" * 16, None)]
        before = self.ask("GET", "overview")
        for method, path, body in every:
            with self.subTest(path):
                self.ask(method, path, body, expected=401, token="")
                self.ask(method, path, body, expected=401, HTTP_AUTHORIZATION=self.basic("anna"))
                self.assertEqual(self.ask(method, path, body, expected=403, token=self.token(scope="openid dav.devices.manage")), {"error": "insufficient_scope"})
                for changes in ({"sub": "person-2"}, {"sub": "person-9"}, {"client_id": "dav-connect-android", "azp": "dav-connect-android"}):
                    self.assertEqual(self.ask(method, path, body, expected=403, token=self.token(**changes)), {"error": "not_an_administrator"})
                self.ask("PURGE", path, expected=405)
        self.identity.revoked.add("t1")
        self.ask("GET", "overview", expected=401)
        self.identity.revoked.clear()
        self.identity.down = True
        self.ask("GET", "overview", expected=503)
        self.identity.down = False
        self.assertEqual(self.ask("GET", "overview"), before)
        for path in ("", "nothing", "overview/", "people/", "people/../x", "people/a~b", "history/anna/home/0x", "places/anna", "people/ben/devices/zz"):
            self.ask("GET", path or PATH, expected=404)

    def test_without_an_administrator_in_the_settings_nothing_is_there(self):
        self.app = self.inner
        self.ask("GET", "overview", expected=404)
        for wrong in ([], ["a/b"], [None]):
            with self.assertRaises(ValueError):
                AdminApi(self.inner, Management(self.site), self.site.people, self.inner._verifier, wrong)

    def test_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "dav.toml"

            def read(more, apps='["dav-admin"]'):
                file.write_text(f'data = "/a"\nkey_file = "/b"\nlisten = "127.0.0.1:1"\n[identity]\nissuer = "https://id.example/r"\n'
                                f'client_key_file = "/c"\napps = {apps}\n{more}')
                return read_settings(file)["identity"]["administrators"]
            self.assertEqual(read(""), [])
            self.assertEqual(read('administrators = ["anna"]'), ["anna"])
            for more, apps in (('administrators = "anna"', '["dav-admin"]'), ('administrators = ["a~b"]', '["dav-admin"]'), ('administrators = ["anna"]', '["other"]')):
                with self.assertRaises(BadSettings):
                    read(more, apps)

    def test_an_old_sign_in_only_looks_and_shuts_out(self):
        code = self.changed_calendar()
        old = self.token(auth_time=self.now - 3601)
        half = self.token(auth_time=self.now - 301)
        self.ask("GET", "overview", token=old)
        give = {"owner": "anna", "place": "home", "person": "ben", "may": "look", "until": YEAR, "revision": self.place()["revision"]}
        for method, path, body in (("PUT", "access", give), ("POST", "places", {"owner": "anna", "kind": "calendar", "title": "x", "color": "#112233"}),
                                   ("PATCH", "places/anna/home", {"title": "x"}), ("PATCH", "people/ben", {"name": "x"})):
            self.assertEqual(self.ask(method, path, body, expected=401, token=old), {"error": "insufficient_user_authentication"})
            self.assertIn('max_age="3600"', self.headers["WWW-Authenticate"])
        for method, path, body in (("DELETE", "people/ben", None), ("POST", "go-back", {"owner": "anna", "place": "home", "at": self.at, "code": code}),
                                   ("POST", "undo", {"owner": "anna", "place": "home", "run": "0" * 32, "code": code})):
            self.ask(method, path, body, expected=401, token=half)
            self.assertIn('max_age="300"', self.headers["WWW-Authenticate"])
        # A date in the future is no sign-in either.
        self.ask("DELETE", "people/ben", expected=401, token=self.token(auth_time=self.now + 60))
        # Looking at what would happen, and shutting out, never wait.
        self.ask("POST", "go-back", {"owner": "anna", "place": "home", "at": self.at}, token=old)
        self.ask("PUT", "access", give | {"may": "nothing"}, token=old)
        device = self.ask("GET", "people/ben", token=old)["devices"][0]["id"]
        self.ask("DELETE", f"people/ben/devices/{device}", expected=204, token=old)
        self.phone("ben", "GET", "/ben/home/", expected=401)

    # Sharing

    def test_the_table_and_what_a_change_does(self):
        shown = self.ask("GET", "overview")
        self.assertEqual((shown["you"], [(p["id"], p["name"], p["uses_dav"], p["devices"], p["next_end"]) for p in shown["people"]]),
                         ("anna", [(p, p.title(), True, 1, NOW + 90 * DAY) for p in ("anna", "ben", "cleo")]))
        self.assertEqual(self.place(), {"owner": "anna", "place": "home", "revision": "2", "access": {}, "title": "Anna at home", "kind": "calendar", "color": None})
        self.phone("anna", "PUT", "/anna/home/a.ics", event("a", "Dentist"), 201)
        self.phone("ben", "GET", "/ben/anna~home/a.ics", expected=403)

        self.assertEqual(self.allow("ben", "look"), {"revision": "3"})
        self.assertEqual(self.place()["access"], {"ben": {"may": "look", "until": YEAR}})
        self.assertIn("Dentist", self.phone("ben", "GET", "/ben/anna~home/a.ics"))
        self.phone("ben", "PUT", "/ben/anna~home/b.ics", event("b", "No"), 403)
        self.allow("ben", "change")
        self.phone("ben", "PUT", "/ben/anna~home/b.ics", event("b", "Yes"), 201)
        self.phone("ben", "DELETE", "/ben/anna~home/b.ics")
        self.allow("ben", "nothing")
        self.assertEqual(self.place()["access"], {})
        self.phone("ben", "GET", "/ben/anna~home/a.ics", expected=403)
        self.assertEqual(self.allow("ben", "nothing"), {"revision": self.place()["revision"]}, "a second time changes nothing")
        self.phone("cleo", "GET", "/anna/home/a.ics", expected=403)
        self.allow("ben", "look", until=self.now + 100)
        self.now += 100
        self.assertEqual(self.place()["access"], {}, "it ended")

    def test_what_a_change_refuses(self):
        for changes, status, word in (({"revision": "1"}, 409, "changed_meanwhile"), ({"revision": 2}, 409, "changed_meanwhile"), ({"person": "anna"}, 409, "owner"),
                                      ({"person": "dora"}, 404, "not_found"), ({"person": ["ben"]}, 404, "not_found"), ({"place": "other"}, 404, "not_found"),
                                      ({"owner": "../anna"}, 404, "not_found"), ({"place": None}, 404, "not_found"), ({"until": NOW}, 400, "invalid_request"),
                                      ({"until": NOW + 3661 * DAY}, 400, "invalid_request"), ({"until": "2030"}, 400, "invalid_request"), ({"until": True}, 400, "invalid_request"),
                                      ({"may": "everything"}, 400, "invalid_request"), ({"may": ["look"]}, 400, "invalid_request"), ({"more": 1}, 400, "invalid_request")):
            with self.subTest(changes):
                self.assertEqual(self.allow("ben", "look", expected=status, **changes), {"error": word})
        for raw, more in ((b"{", {}), (b"[]", {}), (b"x" * 5000, {}), (b"{}", {"CONTENT_TYPE": "text/plain"}), (b"{}", {"CONTENT_LENGTH": ""})):
            self.ask("PUT", "access", raw, expected=413 if len(raw) > 4096 else 415 if "CONTENT_TYPE" in more else 400, **more)
        self.assertEqual((self.place()["revision"], self.place()["access"]), ("2", {}))

    def test_somebody_else_is_faster(self):
        policies, right = self.site.policies, self.site.policies.set_grant

        def late(*place_and_grant):
            right("anna", "home", "2", Grant("cleo", PERSON, FULL, YEAR))
            return right(*place_and_grant)
        with patch.object(policies, "set_grant", late):
            self.assertEqual(self.allow("ben", "look", expected=409), {"error": "changed_meanwhile"})
        self.assertEqual(list(self.place()["access"]), ["cleo"])
        with patch.object(policies, "set_grant", side_effect=ValueError("the disk is full")):
            self.allow("ben", "look", expected=500)

        self.allow("ben", "change")
        withdraw, first = policies.revoke_grant, [True]

        def once_late(*args):
            if first and first.pop():
                right("anna", "home", self.place()["revision"], Grant("cleo", PERSON, FULL, YEAR + 1))
            return withdraw(*args)
        with patch.object(policies, "revoke_grant", once_late):
            self.ask("DELETE", "people/ben")
        self.assertEqual(self.place()["access"], {"cleo": {"may": "change", "until": YEAR + 1}})

    def test_a_new_calendar_and_its_look(self):
        made = self.ask("POST", "places", {"owner": "ben", "kind": "calendar", "title": " Swim club 🏊 ", "color": "#a68a7b"}, expected=201)
        book = self.ask("POST", "places", {"owner": "ben", "kind": "contacts", "title": "Doctors", "color": "#1f6f6b"}, expected=201)
        club = self.place("ben", made["place"])
        self.assertEqual((club["title"], club["kind"], club["color"]), ("Swim club 🏊", "calendar", "#a68a7b"))
        self.assertEqual((self.place("ben", book["place"])["kind"], self.place("ben", book["place"])["color"]), ("contacts", "#1f6f6b"))
        path = f"/ben/{made['place']}/"
        self.phone("ben", "PUT", path + "a.ics", event("a", "Meet"), 201)
        self.ask("PATCH", f"places/ben/{made['place']}", {"title": "Swimming", "color": "#3566b8"}, expected=204)
        ask = '<propfind xmlns="DAV:" xmlns:I="http://apple.com/ns/ical/"><prop><displayname/><I:calendar-color/></prop></propfind>'
        seen = self.phone("ben", "PROPFIND", path, ask, 207)
        self.assertTrue("Swimming" in seen and "#3566b8" in seen, seen)
        self.assertIn("Meet", self.phone("ben", "GET", path + "a.ics"))
        for wrong in ({"owner": "dora"}, {"kind": "tasks"}, {"kind": ["calendar"]}, {"title": ""}, {"title": "a\nb"}, {"title": "x" * 61}, {"title": "a\u202eb"}, {"title": 5},
                      {"color": "red"}, {"color": "#12345"}, {"color": "#1234567"}, {"color": None}):
            self.ask("POST", "places", {"owner": "ben", "kind": "calendar", "title": "x", "color": "#112233"} | wrong, expected=404 if "owner" in wrong else 400)
        for wrong in ({}, {"title": ""}, {"color": "blue"}, {"tag": "VADDRESSBOOK"}):
            self.ask("PATCH", f"places/ben/{made['place']}", wrong, expected=400)
        self.ask("PATCH", "places/ben/other", {"title": "x"}, expected=404)
        with patch("services.dav_policy.management.MAX_PLACES", 5):
            self.ask("POST", "places", {"owner": "ben", "kind": "calendar", "title": "x", "color": "#112233"}, expected=409)

    # People

    def test_people_and_devices(self):
        self.ask("PATCH", "people/ben", {"name": "Ben López"}, expected=204)
        ben = self.ask("GET", "people/ben")
        self.assertEqual((ben["name"], [(d["name"], d["access"], d["expires_at"]) for d in ben["devices"]]), ("Ben López", [("phone", "full", NOW + 90 * DAY)]))
        self.assertNotIn(self.words["ben"][21:], json.dumps(ben))
        self.ask("PATCH", "people/ben", {"name": ""}, expected=400)
        for path in ("people/dora", f"people/cleo/devices/{ben['devices'][0]['id']}", "people/ben/devices/" + "0" * 16):
            self.ask("DELETE" if "devices" in path else "GET", path, expected=404)
        self.phone("ben", "PROPFIND", "/ben/home/", expected=207)
        self.ask("DELETE", f"people/ben/devices/{ben['devices'][0]['id']}", expected=204)
        self.phone("ben", "PROPFIND", "/ben/home/", expected=401)
        self.assertEqual(self.ask("GET", "people/ben")["devices"], [])
        self.phone("cleo", "PROPFIND", "/cleo/home/", expected=207)

    def test_taking_a_person_out(self):
        self.allow("ben", "change")
        self.site.policies.set_grant("ben", "home", "2", Grant("cleo", PERSON, FULL, YEAR))
        self.assertEqual(self.ask("DELETE", "people/ben"), {"withdrawn_devices": 1})
        self.phone("ben", "PROPFIND", "/ben/home/", expected=401)
        self.assertIsNone(self.site.people.actor(self.identity.issuer, "person-2"))
        shown = self.ask("GET", "overview")
        self.assertEqual(next(p for p in shown["people"] if p["id"] == "ben")["uses_dav"], False)
        self.assertEqual(self.place()["access"], {}, "nothing is left for somebody who comes back")
        self.assertEqual(self.place("ben")["access"], {"cleo": {"may": "change", "until": YEAR}})
        self.phone("cleo", "PUT", "/cleo/ben~home/a.ics", event("a", "Still works"), 201)
        self.assertEqual(self.ask("DELETE", "people/anna", expected=409), {"error": "administrator"})
        self.phone("anna", "PROPFIND", "/anna/home/", expected=207)
        self.ask("DELETE", "people/dora", expected=404)

    # Going back

    def changed_calendar(self):
        self.allow("ben", "change")
        self.phone("anna", "PUT", "/anna/home/a.ics", event("a", "Dentist"), 201)
        self.phone("anna", "PUT", "/anna/home/b.ics", event("b", "Soccer"), 201)
        self.now += 3600
        self.at = self.now - 60
        self.phone("ben", "PUT", "/ben/anna~home/a.ics", event("a", "Dentist", "20270112T113000Z"), 204)
        self.phone("anna", "DELETE", "/anna/home/b.ics")
        self.phone("ben", "PUT", "/ben/anna~home/c.ics", event("c", "Brunch"), 201)
        self.now += 60
        return self.ask("POST", "go-back", {"owner": "anna", "place": "home", "at": self.at})["code"]

    def test_going_back_and_undoing_it(self):
        self.changed_calendar()
        wanted = {"owner": "anna", "place": "home", "at": self.at}
        shown = self.ask("POST", "go-back", wanted)
        self.assertEqual({w["title"]: (w["action"], w["by"], w["what"], w["now"] and w["now"]["start"], w["then"]["start"]) for w in shown["would"]},
                         {"Dentist": ("change", "Ben", "changed", "2027-01-12T11:30:00Z", "2027-01-12T10:00:00Z"),
                          "Soccer": ("bring_back", "Anna", "deleted", None, "2027-01-12T10:00:00Z")})
        self.assertEqual(shown["stays"], 1)
        self.assertNotIn("Brunch", json.dumps(shown), "what stays is only counted")
        self.assertIn("113000", self.phone("anna", "GET", "/anna/home/a.ics"), "looking changes nothing")
        self.ask("POST", "go-back", wanted | {"code": "0" * 12}, expected=409)

        self.phone("ben", "GET", "/ben/anna~home/a.ics")
        done = self.ask("POST", "go-back", wanted | {"code": shown["code"]})
        self.assertEqual(done["done"], 2)
        # Ben's phone was served just before in this thread. It must not get the blame.
        self.assertEqual([c["who"] for c in self.site.history.list("anna", "home", limit=2)], [None, None])
        self.assertIn("T100000", self.phone("ben", "GET", "/ben/anna~home/a.ics"))
        self.assertIn("Soccer", self.phone("anna", "GET", "/anna/home/b.ics"))

        undo = {"owner": "anna", "place": "home", "run": done["undo"]}
        code = self.ask("POST", "undo", undo)["code"]
        self.assertEqual(self.ask("POST", "undo", undo | {"code": code})["done"], 2)
        self.phone("anna", "GET", "/anna/home/b.ics", expected=404)

    def test_going_back_refuses(self):
        code = self.changed_calendar()
        wanted = {"owner": "anna", "place": "home", "at": self.at}
        self.phone("ben", "PUT", "/ben/anna~home/a.ics", event("a", "Changed once more"), 204)
        self.assertEqual(self.ask("POST", "go-back", wanted | {"code": code}, expected=409), {"error": "look_again"})
        self.assertIn("once more", self.phone("anna", "GET", "/anna/home/a.ics"))
        for changes, status in (({"at": self.now + 1}, 400), ({"at": "today"}, 400), ({"at": -1}, 400), ({"code": 5}, 400), ({"place": "other"}, 404), ({"at": NOW - 41 * DAY}, 409)):
            self.ask("POST", "go-back", wanted | changes, expected=status)
        self.assertEqual(self.ask("POST", "go-back", wanted | {"at": self.now}), {"would": [], "stays": 0, "code": None})
        for run, status in (("x", 400), (None, 400), ("0" * 32, 409)):
            self.ask("POST", "undo", {"owner": "anna", "place": "home", "run": run}, expected=status)

    def test_the_time_line_has_no_contents(self):
        self.changed_calendar()
        line = self.ask("GET", "history/anna/home/14")
        self.assertEqual([c["what"] for c in line["changes"]], ["new", "new", "changed", "deleted", "new"])
        self.assertEqual({key for c in line["changes"] for key in c}, {"at", "what"})
        self.assertEqual(line["since"], self.now - 14 * DAY)
        self.now += 2 * DAY
        self.assertEqual(self.ask("GET", "history/anna/home/1")["changes"], [])
        for days in ("0", "32"):
            self.ask("GET", f"history/anna/home/{days}", expected=400)
        self.ask("GET", "history/anna/other/7", expected=404)

    def test_nothing_private_in_the_log_or_after_a_fault(self):
        with patch.object(self.site.engine, "describe", side_effect=RuntimeError("Dentist of anna")):
            self.assertEqual(self.ask("GET", "overview", expected=500), {"error": "server_error"})
        self.ask("GET", "overview", expected=403, token=self.token(sub="person-2"))
        self.assertEqual(self.log, ["failed", "not an administrator"])
        self.assertEqual((self.headers["Cache-Control"], self.headers["X-Content-Type-Options"]), ("no-store", "nosniff"))

    def test_when_an_entry_is(self):
        zone = ("BEGIN:VCALENDAR\r\nBEGIN:VTIMEZONE\r\nTZID:X\r\nBEGIN:STANDARD\r\nDTSTART:19701101T020000\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n"
                "BEGIN:VEVENT\r\n%s\r\nSUMMARY:A\r\nEND:VEVENT\r\n")
        for line, start in (("DTSTART;TZID=America/Chicago:20270112T100000", "2027-01-12T16:00:00Z"), ('DTSTART;TZID="Europe/Berlin":20270712T100000', "2027-07-12T08:00:00Z"),
                            ("DTSTART;VALUE=DATE:20270112", "2027-01-12"), ("DTSTART:20270112T100000", "2027-01-12T10:00:00"), ("DTSTART:20270112T100000Z", "2027-01-12T10:00:00Z"),
                            ("DTSTART;TZID=Somewhere/Odd:20270112T100000", None), ("DTSTART;TZID=../../etc/passwd:20270112T100000", None), ("DTSTART:nonsense", None)):
            self.assertEqual(facts(zone % line), {"title": "A", "start": start}, line)
        self.assertEqual(facts("BEGIN:VCARD\r\nFN:Aunt\r\nEND:VCARD\r\n"), {"title": "Aunt", "start": None})


if __name__ == "__main__":
    unittest.main()
