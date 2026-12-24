# SPDX-License-Identifier: GPL-3.0-or-later
"""The refusals that Identity's profile asks of every service."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import ssl
import sys
import tempfile
import unittest

from cryptography.hazmat.primitives.asymmetric import ec, rsa

sys.path.insert(0, str(Path(__file__).parent))
from identity_stand_in import KEY, NOW, OTHER, PEM, PKCS8, PLAIN, Identity, jwk  # noqa: E402

from services.dav_policy.identity_tokens import ClientKey, Denied, IdentityVerifier  # noqa: E402

SCOPE = "dav.devices.manage"


class IdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        private = ec.generate_private_key(ec.SECP256R1())
        self.key = ClientKey(private)
        self.key.public_key = private.public_key()
        self.identity = Identity(self.folder, self.key)
        self.addCleanup(self.identity.close)
        self.now = NOW
        self.verifier = self.connect()

    def connect(self, **changes):
        return IdentityVerifier(**dict(issuer=self.identity.issuer, audience="dav-api", key=self.key,
                                       clients={"dav-admin"}, context=self.identity.trust,
                                       clock=lambda: self.now) | changes)

    def assertDenied(self, token, code, reason, scope=SCOPE, verifier=None):
        with self.assertRaises(Denied) as caught:
            (verifier or self.verifier).person(token, scope)
        self.assertEqual((caught.exception.code, caught.exception.reason), (code, reason))

    def refused(self, reason, key=KEY, headers=None, **changes):
        self.assertDenied(self.identity.token(key, headers, **changes), "invalid_token", reason)

    def test_accepts_a_person(self):
        person = self.verifier.person(self.identity.token(), SCOPE)
        self.assertEqual((person.issuer, person.subject, person.client_id, person.signed_in_at),
                         (self.identity.issuer, "person-1", "dav-admin", NOW - 60))
        self.verifier.person(self.identity.token(aud=["dav-api"], jti="t2"), SCOPE)
        self.assertEqual(self.identity.requests.count("/certs"), 1)

    def test_refuses_other_claims(self):
        for reason, changes in (
                ("issuer", dict(iss=self.identity.issuer + "x")), ("issuer", dict(iss=None)),
                ("audience", dict(aud="mesh-api")), ("audience", dict(aud=["dav-api", "mesh-api"])),
                ("audience", dict(aud=[])), ("audience", dict(aud=None)),
                ("time", dict(iat=None)), ("time", dict(exp=None)), ("time", dict(iat="1")), ("time", dict(exp=True)),
                ("time", dict(nbf="soon")), ("time", dict(iat=NOW + 0.5)),
                ("not_yet_valid", dict(iat=NOW + 6, exp=NOW + 100)), ("not_yet_valid", dict(nbf=NOW + 6)),
                ("expired", dict(iat=NOW - 200, exp=NOW - 5)), ("expired", dict(iat=NOW - 306, exp=NOW + 10)),
                ("lifetime", dict(iat=NOW - 10, exp=NOW + 291)),
                ("claims", dict(sub=None)), ("claims", dict(sub="")), ("claims", dict(jti=None)),
                ("claims", dict(scope=None)), ("claims", dict(client_id=None)), ("claims", dict(sub=5)),
                ("unsupported", dict(cnf={})), ("unsupported", dict(act={"sub": "x"})), ("unsupported", dict(may_act={})),
                ("client_mismatch", dict(azp="other")), ("client_mismatch", dict(azp=None)),
                ("unregistered_client", dict(azp="other", client_id="other")),
                ("caller_type", dict(auth_time=None)), ("caller_type", dict(auth_time="now"))):
            with self.subTest(reason=reason, changes=changes):
                self.refused(reason, **changes)
        self.assertNotIn("/introspect", self.identity.requests)

    def test_scope_is_exact(self):
        for scope in ("openid", "dav.devices", "dav.devices.manage.all", "xdav.devices.manage", "dav.devices.manage\tx"):
            self.assertDenied(self.identity.token(scope=scope), "insufficient_scope", "scope")

    def test_refuses_forged_and_malformed_tokens(self):
        good = self.identity.token()
        head, body, signature = good.split(".")
        other_body = self.identity.token(sub="person-2").split(".")[1]
        for token, reason in (
                (None, "size"), ("", "size"), ("a" * 8193, "size"), ("a.b.c", "format"), (good + ".x", "format"),
                (f"{head}.{body}.", "signature"), (f"{head}.{other_body}.{signature}", "signature"),
                (self.identity.token(OTHER), "signature"), (self.identity.token(headers={"typ": "JWT"}), "type"),
                (self.identity.token(headers={"kid": "two"}), "key"), (self.identity.token(headers={"kid": ""}), "key"),
                (self.identity.token(headers={"alg": "RS512"}), "format"),
                (self.identity.token("a" * 64, headers={"alg": "HS256"}), "format"),
                (self.identity.token(None, headers={"alg": "none"}), "format")):
            with self.subTest(reason=reason):
                self.assertDenied(token, "invalid_token", reason)

    def test_unusable_token_causes_no_request(self):
        for token in (None, "a.b.c", self.identity.token(iss="https://evil.example"), self.identity.token(headers={"typ": "x"})):
            with self.assertRaises(Denied):
                self.verifier.person(token, SCOPE)
        self.assertEqual(self.identity.requests, [])

    def test_tolerance(self):
        self.now = NOW + 294
        self.verifier.person(self.identity.token(), SCOPE)
        self.now = NOW + 295
        self.refused("expired", jti="t2")

    def test_revoked_token_stops_at_once(self):
        token = self.identity.token()
        self.verifier.person(token, SCOPE)
        self.identity.revoked.add("t1")
        self.assertDenied(token, "invalid_token", "inactive")

    def test_online_answer_must_fit(self):
        token = self.identity.token()
        for change, code, reason in (
                ({"active": "true"}, "invalid_token", "inactive"), ({"active": 1}, "invalid_token", "inactive"),
                ({"sub": "person-2"}, "invalid_token", "introspection_mismatch"),
                ({"iss": "x"}, "invalid_token", "introspection_mismatch"),
                ({"client_id": "x"}, "invalid_token", "introspection_mismatch"),
                ({"jti": "x"}, "invalid_token", "introspection_mismatch"),
                ({"scope": "openid"}, "insufficient_scope", "scope")):
            self.identity.change = lambda path, answer: answer | change if path == "/introspect" else answer
            self.assertDenied(token, code, reason)

    def test_unclear_online_answers_refuse(self):
        token = self.identity.token()
        self.verifier.person(token, SCOPE)
        for answer in ((500, "application/json", {}), (302, "application/json", {}), (200, "text/html", {"active": True}),
                       (200, "application/json", b"[]"), (200, "application/json", b"{"),
                       (200, "application/json", b'{"active": true}' + b" " * 70000)):
            self.identity.change = lambda path, _: answer if path == "/introspect" else _
            self.assertDenied(token, "temporarily_unavailable", "introspection")
        self.assertEqual(self.identity.requests.count("/certs"), 1)

    def test_outage_refuses_everyone_and_ends(self):
        token = self.identity.token()
        self.identity.down = True
        self.assertDenied(token, "temporarily_unavailable", "keys")
        asked = len(self.identity.requests)
        self.assertDenied(token, "temporarily_unavailable", "keys")
        self.assertEqual(len(self.identity.requests), asked)
        self.identity.down = False
        self.now += 1
        self.verifier.person(token, SCOPE)
        # Old keys do not help when Identity is gone.
        self.identity.down = True
        self.now = NOW + 301
        self.assertDenied(self.identity.token(iat=self.now, exp=self.now + 60), "temporarily_unavailable", "keys")

    def test_new_and_withdrawn_keys(self):
        self.verifier.person(self.identity.token(), SCOPE)
        self.identity.keys = [jwk(OTHER, "two")]
        two = self.identity.token(OTHER, {"kid": "two"})
        self.assertDenied(two, "invalid_token", "key")
        self.now += 30
        self.verifier.person(two, SCOPE)
        self.refused("key", jti="t2")

    def test_only_proper_signing_keys(self):
        small = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        for keys, key in (([jwk(small, "one")], small), ([jwk(KEY, "one", use="enc")], KEY), ([jwk(KEY, "one", alg="RS512")], KEY),
                          ([jwk(KEY, "one"), jwk(OTHER, "one")], KEY), ([jwk(KEY, "one"), jwk(OTHER, "one")], OTHER),
                          ([jwk(KEY, "one", n="!")], KEY), ([{"kid": "one", "kty": "oct", "k": "a", "use": "sig"}], KEY)):
            self.identity.keys = keys
            self.assertDenied(self.identity.token(key), "invalid_token", "key", verifier=self.connect())

    def test_metadata_must_belong_to_the_issuer(self):
        at = self.identity.issuer
        for change in ({"issuer": "https://evil.example"}, {"jwks_uri": "https://evil.example/realms/family/certs"},
                       {"jwks_uri": at.replace("https", "http") + "/certs"}, {"introspection_endpoint": at + "/../x"},
                       {"introspection_endpoint": at.replace("family", "other") + "/introspect"}, {"jwks_uri": None}):
            self.identity.change = lambda path, answer: answer | change if "well-known" in path else answer
            self.assertDenied(self.identity.token(), "temporarily_unavailable", "keys", verifier=self.connect())

    def test_unknown_certificate_refuses(self):
        self.assertDenied(self.identity.token(), "temporarily_unavailable", "keys",
                          verifier=self.connect(context=ssl.create_default_context()))
        self.assertEqual(self.identity.requests, [])

    def test_one_person_cannot_use_up_identity(self):
        for i in range(60):
            self.verifier.person(self.identity.token(jti=f"a{i}"), SCOPE)
        self.assertDenied(self.identity.token(), "temporarily_unavailable", "busy")
        self.verifier.person(self.identity.token(sub="person-2"), SCOPE)
        self.now += 1
        self.verifier.person(self.identity.token(), SCOPE)

    def test_many_at_once_read_the_keys_once(self):
        tokens = [self.identity.token(jti=f"a{i}", sub=f"person-{i}") for i in range(20)]
        with ThreadPoolExecutor(20) as pool:
            people = list(pool.map(lambda token: self.verifier.person(token, SCOPE).subject, tokens))
        self.assertEqual(people, [f"person-{i}" for i in range(20)])
        self.assertEqual(self.identity.requests.count("/certs"), 1)
        self.assertEqual(len(self.identity.proofs), 20)

    def test_configuration(self):
        for changes in (dict(issuer="http://localhost/realms/family"), dict(issuer=self.identity.issuer + "/"),
                        dict(issuer="https://a@localhost/x"), dict(issuer="https://localhost/x?y"), dict(audience=""),
                        dict(clients=()), dict(clients={""}), dict(key="secret")):
            with self.assertRaises(ValueError):
                self.connect(**changes)
        careless = ssl.create_default_context()
        careless.check_hostname = False
        with self.assertRaises(ValueError):
            self.connect(context=careless)

    def test_client_key_file(self):
        path = self.folder / "dav-api.key"
        private = ec.generate_private_key(ec.SECP256R1())
        path.write_bytes(private.private_bytes(PEM, PKCS8, PLAIN))
        path.chmod(0o600)
        self.assertEqual(ClientKey.load(path).key_id, ClientKey(private).key_id)
        link = self.folder / "link"
        link.symlink_to(path)
        wrong = {"open": path.read_bytes(), "empty": b"", "long": path.read_bytes() + b"\n" * 4096,
                 "curve": ec.generate_private_key(ec.SECP384R1()).private_bytes(PEM, PKCS8, PLAIN),
                 "rsa": KEY.private_bytes(PEM, PKCS8, PLAIN)}
        for name, raw in wrong.items():
            (self.folder / name).write_bytes(raw)
            (self.folder / name).chmod(0o644 if name == "open" else 0o600)
        os.mkfifo(self.folder / "pipe", 0o600)
        for name in (*wrong, "link", "pipe", "missing"):
            with self.assertRaises(ValueError, msg=name) as caught:
                ClientKey.load(self.folder / name)
            self.assertIsNone(caught.exception.__cause__)


if __name__ == "__main__":
    unittest.main()
