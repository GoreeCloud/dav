# SPDX-License-Identifier: GPL-3.0-or-later
"""From a sign-in with a made-up Identity to a calendar on the installed engine."""
from base64 import b64encode
from contextlib import closing
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, str(Path(__file__).parents[1]))
from identity_stand_in import NOW, Identity  # noqa: E402

spec = importlib.util.spec_from_file_location("api_base", Path(__file__).with_name("test_guarded_restore.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from services.dav_policy.access import configuration  # noqa: E402 (path set by base)
from services.dav_policy.device_api import ABOUT, OWN, PATH, DeviceApi, People  # noqa: E402
from services.dav_policy.device_keys import DeviceKeys  # noqa: E402
from services.dav_policy.kept_versions import KeptVersions  # noqa: E402
from services.dav_policy.identity_tokens import ClientKey, IdentityVerifier  # noqa: E402
from services.dav_policy.privacy import PERSON  # noqa: E402

PHONE = {"name": "phone", "access": "full", "days": 30}


class DeviceApiTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        private = ec.generate_private_key(ec.SECP256R1())
        key = ClientKey(private)
        key.public_key = private.public_key()
        self.identity = Identity(self.root, key)
        self.addCleanup(self.identity.close)
        self.now, self.log = NOW, []
        self.journal = base.RecoveryJournal(
            self.root / "journal.sqlite", codec=base.FixturePayloadCodec(base.AESGCM.generate_key(bit_length=256)))
        store = base.FamilyPolicyStore(self.journal)
        self.keys, self.people = DeviceKeys(self.journal), People(self.journal)
        settings = configuration(self.root / "store", self.keys, base.FixturePolicyGate(store),
                                 KeptVersions(self.journal, days=365, clock=lambda: self.now), clock=lambda: self.now)
        settings.update({"auth": {"delay": "0"}}, "test")
        engine = base.DavEngine(settings)
        fence = base.WriteFence(engine, self.journal)
        self.addCleanup(fence.close)
        verifier = IdentityVerifier(issuer=self.identity.issuer, audience="dav-api", key=key, clients={"dav-admin"},
                                    context=self.identity.trust, clock=lambda: self.now)
        self.fence = fence
        self.about = {"resource": "https://dav.example.org"}
        self.app = DeviceApi(fence, self.keys, self.people, verifier, about=self.about, clock=lambda: self.now, log=self.log.append)
        for number, name in enumerate(("anna", "ben"), 1):
            self.people.link(self.identity.issuer, f"person-{number}", name)
            store.create(name, "home")
            engine.create_collection(name, "home", "VCALENDAR", "Home")
            store.add_grant(name, "home", "1", base.Grant(
                name, PERSON, frozenset({"read", "write", "delete"}), NOW + 10**8))

    def send(self, method, path=PATH, body=None, *, expected, token="", kind="application/json", **headers):
        raw = body if isinstance(body, bytes) else b"" if body is None else json.dumps(body).encode()
        environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": str(len(raw)),
                   "CONTENT_TYPE": kind, "wsgi.input": io.BytesIO(raw), "HTTP_DEPTH": "0"}
        if token is not None:
            environ["HTTP_AUTHORIZATION"] = "Bearer " + (token or self.identity.token())
        environ |= headers
        environ = {name: value for name, value in environ.items() if value is not None}
        setup_testing_defaults(environ)
        answer = {}

        def start(status, pairs, exc_info=None):
            answer.update(code=int(status.split()[0]), headers=dict(pairs))
        content = b"".join(self.app(environ, start)).decode()
        self.assertEqual(answer["code"], expected, content)
        self.headers = answer["headers"]
        return json.loads(content) if content and self.headers.get("Content-Type") == "application/json" else content

    def calendar(self, method, path, password, expected, body=b"", user="anna"):
        login = b64encode(f"{user}:{password}".encode()).decode()
        return self.send(method, path, body, expected=expected, kind="text/calendar", HTTP_AUTHORIZATION="Basic " + login)

    def ben(self, **changes):
        return self.identity.token(sub="person-2", **changes)

    def test_from_the_sign_in_to_the_calendar_and_out_again(self):
        made = self.send("POST", body=PHONE, expected=201)
        self.assertEqual((made["user"], made["name"], made["access"], made["active"]), ("anna", "phone", "full", True))
        self.assertEqual(self.headers["Cache-Control"], "no-store")
        event = base.event("a", "Dentist").encode()
        self.calendar("PUT", "/anna/home/a.ics", made["password"], 201, event)
        self.assertIn("Dentist", self.calendar("GET", "/anna/home/a.ics", made["password"], 200))
        self.calendar("GET", "/ben/home/", made["password"], 403)
        self.send("DELETE", f"{PATH}/{made['id']}", expected=204)
        self.calendar("GET", "/anna/home/a.ics", made["password"], 401)
        listed = self.send("GET", expected=200)
        self.assertEqual([(d["id"], d["active"]) for d in listed["devices"]], [(made["id"], False)])

    def test_reading_device(self):
        made = self.send("POST", body=PHONE | {"access": "read"}, expected=201)
        self.calendar("GET", "/anna/home/a.ics", made["password"], 404)
        self.calendar("PUT", "/anna/home/a.ics", made["password"], 403, base.event("a", "x").encode())

    def test_password_is_shown_once(self):
        made = self.send("POST", body=PHONE, expected=201)
        self.assertNotIn(made["password"], json.dumps(self.send("GET", expected=200)))
        self.assertNotIn("password", self.send("GET", expected=200)["devices"][0])

    def test_nobody_sees_or_withdraws_the_devices_of_someone_else(self):
        made = self.send("POST", body=PHONE, expected=201)
        self.assertEqual(self.send("GET", token=self.ben(), expected=200)["devices"], [])
        self.send("DELETE", f"{PATH}/{made['id']}", token=self.ben(), expected=404)
        self.calendar("GET", "/anna/home/a.ics", made["password"], 404)
        self.assertEqual(self.send("POST", body=PHONE, token=self.ben(jti="b2"), expected=201)["user"], "ben")

    def test_a_valid_sign_in_alone_opens_nothing(self):
        """Nobody gets an account by signing in."""
        stranger = self.identity.token(sub="person-3")
        for method, body in (("GET", None), ("POST", PHONE)):
            self.assertEqual(self.send(method, body=body, token=stranger, expected=403), {"error": "no_account"})
        self.assertEqual(self.keys.list(), ())
        self.people.unlink(self.identity.issuer, "person-2")
        self.send("GET", token=self.ben(), expected=403)

    def test_making_one_needs_a_recent_sign_in_and_withdrawing_does_not(self):
        made = self.send("POST", body=PHONE, token=self.identity.token(auth_time=NOW - 300), expected=201)
        old = self.identity.token(auth_time=NOW - 301)
        answer = self.send("POST", body=PHONE | {"name": "tablet"}, token=old, expected=401)
        self.assertEqual(answer, {"error": "insufficient_user_authentication"})
        self.assertIn('max_age="300"', self.headers["WWW-Authenticate"])
        self.send("POST", body=PHONE | {"name": "tablet"}, token=self.identity.token(auth_time=NOW + 60), expected=401)
        self.send("GET", token=old, expected=200)
        self.send("DELETE", f"{PATH}/{made['id']}", token=old, expected=204)

    def test_refused_tokens(self):
        for token, status, error in (
                (None, 401, "invalid_token"), ("x.y.z", 401, "invalid_token"),
                (self.identity.token(aud="mesh-api"), 401, "invalid_token"),
                (self.identity.token(auth_time=None), 401, "invalid_token"),
                (self.identity.token(scope="openid"), 403, "insufficient_scope")):
            self.assertEqual(self.send("POST", body=PHONE, token=token, expected=status), {"error": error})
            self.assertIn("Bearer", self.headers["WWW-Authenticate"])
        self.identity.revoked.add("t1")
        self.send("GET", expected=401)
        self.send("GET", expected=401, HTTP_AUTHORIZATION="Basic YW5uYTp4")
        self.assertEqual(self.keys.list(), ())

    def test_device_password_does_not_open_this_page(self):
        made = self.send("POST", body=PHONE, expected=201)
        self.calendar("GET", PATH, made["password"], 401)
        self.send("GET", token=made["password"], expected=401)

    def test_a_device_looks_after_its_own_password(self):
        made = self.send("POST", body=PHONE, expected=201)
        other = self.send("POST", body=PHONE | {"name": "tablet"}, expected=201)
        self.identity.down = True
        own = self.calendar("GET", OWN, made["password"], 200)
        self.assertEqual(own, {name: value for name, value in made.items() if name != "password"})
        self.assertEqual(self.headers["Cache-Control"], "no-store")
        self.calendar("DELETE", OWN, made["password"], 204)
        for path in (OWN, "/anna/home/"):
            self.calendar("GET", path, made["password"], 401)
        self.calendar("DELETE", OWN, made["password"], 401)
        self.assertEqual(self.calendar("GET", OWN, other["password"], 200)["name"], "tablet")
        self.now += 30 * 86400
        self.calendar("GET", OWN, other["password"], 401)

    def test_nobody_else_looks_after_it(self):
        made = self.send("POST", body=PHONE, expected=201)
        for login in (None, "Basic", "Basic !", "Basic " + b64encode(b"anna").decode(), "Basic " + b64encode(b"\xff:x").decode(),
                      "Basic " + b64encode(f"ben:{made['password']}".encode()).decode(),
                      "Basic " + b64encode(f"anna:{made['password'][:-1]}".encode()).decode(), "Bearer " + self.identity.token()):
            for method in ("GET", "DELETE"):
                answer = self.send(method, OWN, token=None, HTTP_AUTHORIZATION=login, expected=401)
                self.assertEqual(answer, {"error": "invalid_password"})
                self.assertIn("Basic", self.headers["WWW-Authenticate"])
        self.calendar("POST", OWN, made["password"], 405)
        self.assertEqual(self.calendar("GET", OWN, made["password"], 200)["id"], made["id"])

    def test_where_people_sign_in(self):
        self.assertEqual(self.send("GET", ABOUT, token=None, expected=200), self.about)
        self.send("POST", ABOUT, token=None, body={}, expected=405)
        # Without Identity only the devices' own page is there.
        made = self.send("POST", body=PHONE, expected=201)
        self.app = DeviceApi(self.fence, self.keys, self.people, clock=lambda: self.now)
        for path in (ABOUT, PATH, f"{PATH}/{made['id']}"):
            self.send("GET", path, expected=404)
        self.assertEqual(self.calendar("GET", OWN, made["password"], 200)["user"], "anna")
        self.calendar("GET", "/anna/home/", made["password"], 200)

    def test_calendars_keep_working_while_identity_is_down(self):
        made = self.send("POST", body=PHONE, expected=201)
        self.identity.down = True
        self.calendar("PUT", "/anna/home/a.ics", made["password"], 201, base.event("a", "x").encode())
        self.assertEqual(self.send("GET", expected=503), {"error": "temporarily_unavailable"})
        self.assertIn("Retry-After", self.headers)

    def test_wrong_requests(self):
        for body in (None, b"", b"{", b"[]", b"null", {}, PHONE | {"more": 1}, {"name": "phone", "days": 1},
                     PHONE | {"name": "../x"}, PHONE | {"name": "_person"}, PHONE | {"name": ""}, PHONE | {"name": 5},
                     PHONE | {"access": "all"}, PHONE | {"access": ["read"]}, PHONE | {"days": 0},
                     PHONE | {"days": 367}, PHONE | {"days": True}, PHONE | {"days": 1.5}):
            self.assertEqual(self.send("POST", body=body, expected=400), {"error": "invalid_request"})
        self.send("POST", body=PHONE, kind="text/plain", expected=415)
        self.send("POST", body=b" " * 4097, expected=413)
        self.send("POST", body=PHONE, expected=400, CONTENT_LENGTH="x")
        self.assertEqual(self.keys.list(), ())
        self.send("PUT", expected=405)
        self.assertEqual(self.headers["Allow"], "GET, POST")
        self.send("GET", PATH + "/" + "0" * 16, expected=405)
        self.send("DELETE", PATH + "/" + "0" * 16, expected=404)
        for path in ("/.goreecloud/", PATH + "/", PATH + "/x", PATH + "/../devices", "/.goreecloud/other"):
            self.send("GET", path, expected=404)

    def test_names_and_number_of_devices(self):
        self.send("POST", body=PHONE, expected=201)
        self.assertEqual(self.send("POST", body=PHONE, expected=409), {"error": "name_in_use"})
        with patch("services.dav_policy.device_api.MAX_DEVICES", 1):
            self.assertEqual(self.send("POST", body=PHONE | {"name": "b"}, expected=409), {"error": "too_many_devices"})
        self.now += 30 * 86400
        token = self.identity.token(iat=self.now, exp=self.now + 60, auth_time=self.now)
        self.send("POST", body=PHONE, token=token, expected=201)

    def test_nothing_private_in_answers_and_log_when_something_fails(self):
        with patch.object(self.keys, "list", side_effect=RuntimeError("anna secret")):
            self.assertEqual(self.send("GET", expected=500), {"error": "server_error"})
        self.send("GET", token=self.identity.token(aud="x"), expected=401)
        self.assertEqual(self.log, ["failed", "audience"])

    def test_links(self):
        issuer = self.identity.issuer
        for person, actor in (("person-1", "cleo"), ("person-9", "anna"), ("person-9", "a/b"), ("person-9", "_person"),
                              ("", "cleo"), ("a\0b", "cleo")):
            with self.assertRaises(ValueError):
                self.people.link(issuer, person, actor)
        self.assertIsNone(self.people.actor("https://other.example", "person-1"))
        with self.assertRaises(KeyError):
            self.people.unlink(issuer, "person-9")
        # Account names are readable elsewhere in the journal, but not here.
        with closing(self.journal._connect()) as db:
            stored = repr(db.execute("SELECT * FROM identity_links").fetchall())
        self.assertNotIn("person-1", stored)
        self.assertNotIn("anna", stored)


if __name__ == "__main__":
    unittest.main()
