# SPDX-License-Identifier: GPL-3.0-or-later
"""The pages of DAV Admin and the sign-in for them, with a made-up Identity. Above all what is refused."""
from base64 import urlsafe_b64encode
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from wsgiref.util import setup_testing_defaults

from cryptography.hazmat.primitives.asymmetric import ec
import jwt

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from identity_stand_in import KEY, NOW, OTHER, Identity  # noqa: E402

from services.dav_policy import admin, admin_page  # noqa: E402
from services.dav_policy.admin_api import APP, SCOPE, AdminApi  # noqa: E402
from services.dav_policy.admin_page import BACK, COOKIE, FILES, HOME, KINDS, START, AdminPage  # noqa: E402
from services.dav_policy.device_api import DeviceApi  # noqa: E402
from services.dav_policy.identity_tokens import ClientKey, IdentityVerifier  # noqa: E402
from services.dav_policy.management import Management  # noqa: E402
from services.dav_policy.server import BadSettings, Site, read_settings  # noqa: E402
from services.dav_policy.sign_in import SignIn  # noqa: E402

ADDRESS = "https://dav.example.org"


def own_key():
    private = ec.generate_private_key(ec.SECP256R1())
    key = ClientKey(private)
    key.public_key = private.public_key()
    return key


class AdminPageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        settings = {"data": str(root / "data"), "key_file": str(root / "journal.key"), "history": {"days": 365}, "identity": None}
        admin.prepare(settings)
        self.now, self.log, self.asked, self.given = NOW, [], [], []
        site = Site(settings)
        key, self.key = own_key(), own_key()
        self.identity = Identity(root, key)
        self.addCleanup(self.identity.close)
        self.identity.more = {"/token": self.token, "/revoke": self.revoke}
        self.codes, self.refreshes, self.ended, self.number, self.wrong, self.who = {}, {}, [], 0, {}, "person-1"
        verifier = IdentityVerifier(issuer=self.identity.issuer, audience="dav-api", key=key, clients={APP, "dav-connect-android"},
                                    context=self.identity.trust, clock=lambda: self.now)
        for number, person in enumerate(("anna", "ben"), 1):
            site.people.link(self.identity.issuer, f"person-{number}", person)
            site.engine.create_collection(person, "home", "VCALENDAR", f"{person.title()} at home")
            site.policies.create(person, "home")
        inner = DeviceApi(lambda environ, start: (start("207 Multi-Status", []), [b"calendar"])[1], site.keys, site.people, verifier, clock=lambda: self.now)
        inner = AdminApi(inner, Management(site), site.people, verifier, ["anna"], clock=lambda: self.now)
        self.app = AdminPage(inner, SignIn(verifier, self.key, APP, SCOPE, ADDRESS + BACK), verifier, site.people, ["anna"], ADDRESS,
                             clock=lambda: self.now, log=self.log.append)
        self.jar = {}

    # The made-up Identity

    def proven(self, form):
        proof = jwt.decode(form["client_assertion"], self.key.public_key, algorithms=["ES256"], audience=self.identity.issuer,
                           options={"verify_exp": False, "verify_iat": False})
        return proof["sub"] == proof["iss"] == form["client_id"] == APP and "client_secret" not in form

    def token(self, form):
        self.assertTrue(self.proven(form))
        if form["grant_type"] == "authorization_code":
            begun = self.codes.pop(form["code"], None)
            challenge = urlsafe_b64encode(sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            if begun is None or form["redirect_uri"] != begun["redirect_uri"] or challenge != begun["code_challenge"]:
                return 400, "application/json", {"error": "invalid_grant"}
            who, at = self.who, self.now
        elif form["refresh_token"] in self.refreshes:
            begun, (who, at) = None, self.refreshes.pop(form["refresh_token"])
        else:
            return 400, "application/json", {"error": "invalid_grant"}
        self.number += 1
        refresh = f"refresh-{self.number}"
        self.refreshes[refresh] = who, at
        access = self.identity.token(**({"sub": who, "jti": f"a{self.number}", "iat": self.now, "exp": self.now + 300, "auth_time": at,
                                         "scope": "openid dav.server.manage"} | self.wrong.get("access", {})))
        answer = {"access_token": access, "refresh_token": refresh, "expires_in": 300, "token_type": "Bearer"}
        if begun is not None:
            claims = {"iss": self.identity.issuer, "sub": who, "aud": APP, "azp": APP, "iat": self.now, "exp": self.now + 300, "auth_time": at,
                      "nonce": begun["nonce"], "name": "Anna Example", "preferred_username": "anna", "email": "anna@example.org"} | self.wrong.get("id", {})
            answer["id_token"] = jwt.encode(claims, self.wrong.get("key", KEY), "RS256", {"kid": "one", "typ": self.wrong.get("typ", "JWT")})
        self.given += [access, refresh, answer.get("id_token", "")]
        return answer

    def revoke(self, form):
        self.assertTrue(self.proven(form))
        self.refreshes.pop(form["token"], None)
        self.ended.append(form["token"])
        return 200, "text/plain", b""

    # The made-up browser

    def ask(self, method, path, body=None, expected=200, *, jar=None, **environ):
        jar = self.jar if jar is None else jar
        path, _, query = path.partition("?")
        raw = body.encode() if isinstance(body, str) else b"" if body is None else json.dumps(body).encode()
        environ = {"REQUEST_METHOD": method, "PATH_INFO": path if path.startswith("/") else HOME + path, "QUERY_STRING": query, "CONTENT_LENGTH": str(len(raw)),
                   "CONTENT_TYPE": "application/x-www-form-urlencoded" if isinstance(body, str) else "application/json", "wsgi.input": io.BytesIO(raw),
                   "HTTP_COOKIE": "; ".join(f"{k}={v}" for k, v in jar.items())} | ({"HTTP_ORIGIN": ADDRESS} if method != "GET" else {}) | environ
        environ = {k: v for k, v in environ.items() if v is not None}
        setup_testing_defaults(environ)
        answer = {}
        text = b"".join(self.app(environ, lambda status, headers, _=None: answer.update(code=int(status[:3]), headers=headers)))
        self.assertEqual(answer["code"], expected, text[:300])
        self.headers = dict(answer["headers"])
        for name, value in answer["headers"]:
            if name == "Set-Cookie":
                word, _, rest = value.partition(";")
                self.assertEqual(rest.partition("; Max-Age")[0], " Path=/; Secure; HttpOnly; SameSite=Lax")
                name, _, word = word.partition("=")
                jar.pop(name, None) if not word else jar.update({name: word})
        # No answer to a browser holds a token.
        everything = text.decode("latin-1") + repr(answer["headers"])
        self.assertFalse([one for one in self.given if one and one in everything])
        kind = self.headers.get("Content-Type", "")
        return json.loads(text) if kind == "application/json" and text else text if kind.startswith(("image", "font")) else text.decode()

    def data(self, method, path, body=None, expected=200, **environ):
        return self.ask(method, path, body, expected, **{"HTTP_X_DAV_ADMIN": "1"} | environ)

    def begin(self, body=None, **more):
        self.ask("POST", "sign-in", body, 303, **more)
        at = urlsplit(self.headers["Location"])
        wanted = {k: v[0] for k, v in parse_qs(at.query).items()}
        self.assertEqual(f"{at.scheme}://{at.netloc}{at.path}", self.identity.issuer + "/auth")
        self.codes["code-1"] = wanted
        return wanted

    def sign_in(self, body=None, **more):
        wanted = self.begin(body, **more)
        self.ask("GET", f"signed-in?code=code-1&state={wanted['state']}&iss={self.identity.issuer}", expected=303, **more)
        return self.headers["Location"]

    # Signing in

    def test_from_the_first_visit_to_signing_out(self):
        self.ask("GET", "/", expected=303, HTTP_ACCEPT="text/html,*/*")
        self.assertEqual(self.headers["Location"], HOME)
        self.ask("GET", "", expected=303)
        self.assertEqual(self.headers["Location"], HOME + "sign-in")
        page = self.ask("GET", "sign-in")
        self.assertIn('<form method="post" action="sign-in">', page)
        self.assertNotIn("{{", page)
        wanted = self.begin()
        self.assertEqual({k: wanted[k] for k in ("response_type", "client_id", "redirect_uri", "scope", "code_challenge_method")},
                         {"response_type": "code", "client_id": APP, "redirect_uri": ADDRESS + BACK, "scope": "openid dav.server.manage", "code_challenge_method": "S256"})
        self.assertNotIn("prompt", wanted)
        self.assertEqual(set(self.jar), {START})
        self.ask("GET", f"signed-in?code=code-1&state={wanted['state']}", expected=303)
        self.assertEqual((self.headers["Location"], set(self.jar)), (HOME, {COOKIE}))

        self.assertIn("app.js", self.ask("GET", ""))
        self.assertEqual(self.headers["Cache-Control"], "no-store")
        me = self.data("GET", "me")
        self.assertEqual((me["id"], me["name"], me["account"], me["email"], me["signed_in_at"]), ("anna", "Anna Example", "anna", "anna@example.org", NOW))
        shown = self.data("GET", "api/overview")
        self.assertEqual((shown["you"], shown["kept_days"], len(shown["places"])), ("anna", 365, 2))
        self.assertEqual(self.headers["X-Frame-Options"], "DENY")
        self.data("PATCH", "api/people/ben", {"name": "Ben López"}, 204)
        self.ask("GET", "sign-in", expected=303)

        before = dict(self.jar)
        self.ask("POST", "sign-out", expected=303)
        self.assertEqual((self.headers["Location"], self.jar, self.ended, self.refreshes), (HOME + "sign-in?why=out", {}, ["refresh-1"], {}))
        self.assertIn("You are signed out.", self.ask("GET", "sign-in?why=out"))
        self.data("GET", "me", expected=401, jar=before)
        self.assertEqual(self.log, [])

    def test_only_who_began_can_come_back_and_only_once(self):
        good = self.begin()
        jar, state = dict(self.jar), good["state"]
        for name, query, cookies in (("another browser", f"code=code-1&state={state}", {}), ("a made-up word", f"code=code-1&state={state}", {START: "x"}),
                                     ("another state", "code=code-1&state=x", jar), ("used up by that", f"code=code-1&state={state}", jar)):
            with self.subTest(name):
                self.ask("GET", "signed-in?" + query, expected=303, jar=dict(cookies))
                self.assertEqual(self.headers["Location"], HOME + "sign-in?why=failed")
        self.assertIn("code-1", self.codes, "none of them reached Identity")
        for query in ("error=access_denied&state={0}", "state={0}", "code=code-1&code=code-2&state={0}", "code=code-1&state={0}&iss=https://other.example"):
            state = self.begin()["state"]
            self.ask("GET", "signed-in?" + query.format(state), expected=303)
            self.assertEqual((self.headers["Location"], self.jar), (HOME + "sign-in?why=failed", {}))
        state = self.begin()["state"]
        self.now += 600
        self.ask("GET", f"signed-in?code=code-1&state={state}", expected=303)
        self.assertEqual(self.jar, {})
        self.assertEqual(self.given, [])

    def test_a_wrong_answer_from_identity_signs_nobody_in(self):
        for name, wrong, word in (("another nonce", {"id": {"nonce": "x"}}, "failed"), ("for another app", {"id": {"aud": "other"}}, "failed"), ("for two apps", {"id": {"aud": [APP, "other"]}}, "failed"),
                                  ("by another app", {"id": {"azp": "other"}}, "failed"), ("another issuer", {"id": {"iss": "https://other.example"}}, "failed"), ("another key", {"key": OTHER}, "failed"),
                                  ("an access token in its place", {"typ": "at+jwt"}, "failed"), ("too old", {"id": {"iat": NOW - 301}}, "failed"), ("over", {"id": {"exp": NOW - 6}}, "failed"),
                                  ("from the future", {"id": {"auth_time": NOW + 60}}, "failed"), ("without a time", {"id": {"auth_time": None}}, "failed"),
                                  ("two different people", {"id": {"sub": "person-2"}}, "not-yours"), ("without the permission", {"access": {"scope": "openid"}}, "failed"),
                                  ("for another service", {"access": {"aud": "other-api"}}, "failed"), ("from another app", {"access": {"client_id": "dav-connect-android", "azp": "dav-connect-android"}}, "not-yours")):
            with self.subTest(name):
                self.wrong = wrong
                self.assertEqual(self.sign_in(), HOME + "sign-in?why=" + word)
                self.assertEqual(self.jar, {})
        self.wrong, self.who = {}, "person-2"
        self.ended.clear()
        self.assertEqual(self.sign_in(), HOME + "sign-in?why=not-yours")
        self.assertEqual(len(self.ended), 1, "the sign-in is given back")
        self.who = "person-9"
        self.assertEqual(self.sign_in(), HOME + "sign-in?why=not-yours")
        self.assertEqual(self.app._sessions, {})

    def test_when_identity_is_away(self):
        self.identity.down = True
        self.ask("POST", "sign-in", expected=303)
        self.assertEqual(self.headers["Location"], HOME + "sign-in?why=busy")
        self.identity.down = False
        state = self.begin()["state"]
        self.identity.down = True
        self.ask("GET", f"signed-in?code=code-1&state={state}", expected=303)
        self.assertEqual(self.headers["Location"], HOME + "sign-in?why=busy")
        self.assertEqual(self.ask("PROPFIND", "/anna/home/", expected=207), "calendar", "calendars go on")

    def test_signing_in_again_before_a_change(self):
        self.sign_in()
        first = dict(self.jar)
        for _ in range(16):
            self.now += 240
            self.data("GET", "api/overview")
        self.assertEqual(self.data("PATCH", "api/people/ben", {"name": "B"}, 401), {"error": "insufficient_user_authentication"})
        self.data("GET", "api/overview")
        self.assertEqual(self.begin("again=yes")["prompt"], "login")
        self.wrong = {"id": {"auth_time": self.now - 301}}
        self.assertEqual(self.sign_in("again=yes"), HOME + "sign-in?why=failed", "Identity did not ask the person")
        self.wrong = {}
        self.assertEqual(self.sign_in("again=yes"), HOME)
        self.data("PATCH", "api/people/ben", {"name": "B"}, 204)
        self.assertNotEqual(self.jar, first)
        self.data("GET", "me", expected=401, jar=first)

    # While signed in

    def test_another_site_gets_nothing(self):
        self.sign_in()
        self.ask("GET", "me", expected=403)
        self.ask("GET", "api/overview", expected=403)
        for more in ({"HTTP_ORIGIN": "https://other.example"}, {"HTTP_ORIGIN": "null"}, {"HTTP_SEC_FETCH_SITE": "cross-site"}, {"HTTP_SEC_FETCH_SITE": "same-site"}):
            for method, path in (("GET", "api/overview"), ("PATCH", "api/people/ben"), ("GET", "me")):
                self.data(method, path, {"name": "x"}, 403, **more)
            self.ask("POST", "sign-out", expected=403, **more)
            self.ask("POST", "sign-in", expected=403, **more)
        self.data("PATCH", "api/people/ben", {"name": "x"}, 403, HTTP_ORIGIN=None)
        self.ask("POST", "sign-out", expected=403, HTTP_ORIGIN=None)
        self.data("GET", "me")
        self.assertEqual(self.data("GET", "api/people/ben")["name"], "Ben")

    def test_a_cookie_alone_opens_no_other_door(self):
        self.sign_in()
        self.assertEqual(self.data("GET", "/.goreecloud/admin/overview", expected=401), {"error": "invalid_token"})
        self.assertEqual(self.data("GET", "/.goreecloud/devices", expected=401), {"error": "invalid_token"})
        self.data("GET", "api/../devices", expected=404)

    def test_the_sign_in_lasts_as_long_as_identity_says(self):
        self.sign_in()
        self.now += 269
        self.data("GET", "api/overview")
        self.assertEqual(self.number, 1)
        self.now += 2
        self.data("GET", "api/overview")
        self.assertEqual((self.number, set(self.refreshes)), (2, {"refresh-2"}))
        self.now += 280
        self.identity.down = True
        self.assertEqual(self.data("GET", "api/overview", expected=503), {"error": "temporarily_unavailable"})
        self.identity.down = False
        self.data("GET", "api/overview")
        self.refreshes.clear()
        self.now += 280
        self.assertEqual(self.data("GET", "api/overview", expected=401), {"error": "signed_out"})
        self.data("GET", "me", expected=401)

        self.jar = {}
        self.sign_in()
        self.identity.revoked.add(f"a{self.number}")
        self.data("GET", "api/overview", expected=401)
        self.data("GET", "me", expected=401)

    def test_it_ends_by_itself(self):
        self.sign_in()
        self.now += 1799
        self.data("GET", "me")
        self.now += 1800
        self.data("GET", "me", expected=401)
        self.jar = {}
        self.sign_in()
        # Also one that is used all the time ends after twelve hours.
        for seconds in [1790] * 24 + [239]:
            self.now += seconds
            self.data("GET", "me")
        self.now += 1
        self.data("GET", "me", expected=401)

    def test_many_at_once_do_not_fill_the_memory(self):
        with patch.object(admin_page, "MAX_STARTS", 3), patch.object(admin_page, "MAX_SESSIONS", 2):
            for _ in range(5):
                self.begin(jar={})
            self.assertEqual(len(self.app._starts), 3)
            jars = [{}, {}, {}]
            for jar in jars:
                self.now += 1
                self.sign_in(jar=jar)
            self.assertEqual(len(self.app._sessions), 2)
            self.data("GET", "me", expected=401, jar=jars[0])
            self.data("GET", "me", jar=jars[2])

    # Files

    def test_the_files_are_one_version(self):
        version = self.app._files.version
        self.assertIn("font-face", self.ask("GET", f"files/{version}/app.css"))
        self.assertIn("immutable", self.headers["Cache-Control"])
        for path in (f"files/{'0' * 16}/app.css", f"files/{version}/app.html", f"files/{version}/../admin_page.py", f"files/{version}/", "files/", "app.css", "app.html", "nothing", f"files/{version}/LICENSE-inter.txt"):
            self.ask("GET", path, expected=404)
        for path in ("sw.js", "app.webmanifest", "offline"):
            text = self.ask("GET", path)
            self.assertIn(version, text)
            self.assertEqual(self.headers["Cache-Control"], "no-cache")
        self.assertEqual(self.ask("GET", "/favicon.ico")[:4], b"\0\0\1\0")
        self.ask("DELETE", "sign-in", expected=405)
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "app.html").write_text("{{version}}")
            one = admin_page.Files(Path(folder)).version
            (Path(folder) / "app.html").write_text("{{version}} ")
            self.assertNotEqual(admin_page.Files(Path(folder)).version, one)

    def test_every_file_that_a_page_names_exists(self):
        manifest = json.loads(self.ask("GET", "app.webmanifest"))
        self.assertEqual((manifest["id"], manifest["start_url"], manifest["scope"], manifest["display"]), (HOME, HOME, HOME, "standalone"))
        self.assertEqual({i.get("purpose", "any") for i in manifest["icons"]}, {"any", "maskable", "monochrome"})
        named = {i["src"] for i in manifest["icons"]}
        for page in ("sign-in", "offline", "sw.js"):
            named |= set(re.findall(r'(?:href|src|srcset)="(files/[^"]+)"', self.ask("GET", page)))
        named |= {f"files/{self.app._files.version}/{name}" for name in re.findall(r'"((?:icons/)?[a-z-]+\.(?:css|js|woff2|svg))"', (FILES / "sw.js").read_text())}
        self.sign_in()
        named |= set(re.findall(r'(?:href|src)="(files/[^"]+)"', self.ask("GET", "")))
        self.assertGreater(len(named), 10)
        for name in named:
            self.ask("GET", name)

    def test_the_rules_for_scripts_are_strict_and_kept(self):
        self.ask("GET", "sign-in")
        rules = self.headers["Content-Security-Policy"]
        self.assertNotIn("unsafe", rules)
        self.assertIn(f"form-action 'self' {self.identity.issuer.removesuffix('/realms/family')};", rules)
        for file in FILES.rglob("*"):
            text = file.read_text() if file.suffix in (".html", ".js") else ""
            self.assertFalse(re.findall(r"<script>|<style|\sstyle=|\son[a-z]+=\"|innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function", text), file.name)
            self.assertFalse(re.findall(r"(?:src|href)=\"https?:", text) if file.suffix == ".html" else [], file.name)
            self.assertTrue(file.is_dir() or file.suffix in KINDS or file.name == "LICENSE-inter.txt", file.name)

    def test_the_page_shows_only_its_own_words(self):
        self.assertNotIn("script>x", self.ask("GET", "sign-in?why=<script>x"))
        self.assertNotIn('class="said"', self.ask("GET", "sign-in?why=other"))

    def test_nothing_private_in_the_log(self):
        self.sign_in()
        with patch.object(self.app, "_token", side_effect=RuntimeError("refresh-1 of anna")):
            self.assertEqual(self.data("GET", "api/overview", expected=500), {"error": "server_error"})
        self.who = "person-2"
        self.sign_in(jar={})
        self.assertEqual(self.log, ["failed: RuntimeError", "sign-in: not an administrator"])

    def test_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "dav.toml"

            def read(more):
                file.write_text('data = "/a"\nkey_file = "/b"\nlisten = "127.0.0.1:1"\n[identity]\nissuer = "https://id.example/r"\n'
                                f'client_key_file = "/c"\napps = ["dav-admin"]\n{more}')
                return read_settings(file)["identity"]["page_key_file"]
            both = 'administrators = ["anna"]\naddress = "https://dav.example.org"\n'
            self.assertIsNone(read(both))
            self.assertEqual(read(both + 'page_key_file = "/d"'), "/d")
            for more in ('page_key_file = "/d"', 'administrators = ["anna"]\npage_key_file = "/d"', 'address = "https://dav.example.org"\npage_key_file = "/d"',
                         both + "page_key_file = 5", both + 'page_key_file = "/c"', both + 'page_key_file = ""'):
                with self.assertRaises(BadSettings):
                    read(more)


if __name__ == "__main__":
    unittest.main()
