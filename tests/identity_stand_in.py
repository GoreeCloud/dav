# SPDX-License-Identifier: GPL-3.0-or-later
"""A made-up GoreeCloud Identity on this computer, for tests only.

It publishes its metadata and keys over HTTPS and answers whether a token is
still live, but only to a service that proves itself with its own key, once
per proof. It is not the real engine.
"""
import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import ssl
from threading import Thread
from urllib.parse import parse_qs

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID
import jwt

PEM, PKCS8 = serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8
PLAIN = serialization.NoEncryption()
# Making RSA keys is slow, so all tests share these.
KEY, OTHER = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))
NOW = 1_800_000_000


def jwk(key, key_id, **changes):
    entry = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    entry.pop("key_ops", None)
    return entry | {"kid": key_id, "use": "sig", "alg": "RS256"} | changes


def certificate(folder):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    today = datetime.datetime.now(datetime.timezone.utc)
    made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(today - datetime.timedelta(days=1))
            .not_valid_after(today + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), True).sign(key, hashes.SHA256()))
    path = folder / "identity.pem"
    path.write_bytes(key.private_bytes(PEM, PKCS8, PLAIN) + made.public_bytes(PEM))
    return path


class Identity:
    def __init__(self, folder, client):
        self.client, self.requests, self.proofs, self.revoked = client, [], set(), set()
        # What Identity calls each person, as it says with every check.
        self.usernames = {}
        # Further addresses, for tests that sign in.
        self.more = {}
        self.keys, self.down, self.change = [jwk(KEY, "one")], False, lambda path, answer: answer
        path = certificate(folder)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.answer(self, {})

            def do_POST(self):
                outer.answer(self, parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()))

            def log_message(self, *args):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(path)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.issuer = f"https://localhost:{self.server.server_port}/realms/family"
        self.trust = ssl.create_default_context(cafile=path)
        Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def answer(self, handler, form):
        path, _, query = handler.path.removeprefix("/realms/family").partition("?")
        form = form or parse_qs(query)
        self.requests.append(path)
        at = self.issuer
        if path == "/.well-known/openid-configuration":
            out = {"issuer": at, "jwks_uri": at + "/certs", "introspection_endpoint": at + "/introspect", "authorization_endpoint": at + "/auth",
                   "token_endpoint": at + "/token", "revocation_endpoint": at + "/revoke"}
        elif path == "/certs":
            out = {"keys": self.keys}
        elif path in self.more:
            out = None if self.down else self.more[path]({name: values[0] for name, values in form.items()})
        else:
            out = self.introspect({name: values[0] for name, values in form.items()})
        status, kind, out = 200, "application/json", self.change(path, out)
        if isinstance(out, tuple):
            status, kind, out = out
        raw = out if isinstance(out, bytes) else json.dumps(out).encode()
        if self.down or raw == b"null":
            status, raw = 503, b"{}"
        handler.send_response(status)
        handler.send_header("Content-Type", kind)
        handler.send_header("Content-Length", str(len(raw)))
        if status == 302:
            handler.send_header("Location", at + "/certs")
        handler.end_headers()
        handler.wfile.write(raw)

    def introspect(self, form):
        proof = jwt.decode(form["client_assertion"], self.client.public_key, algorithms=["ES256"],
                           audience=self.issuer, options={"verify_exp": False, "verify_iat": False})
        header = jwt.get_unverified_header(form["client_assertion"])
        if (header["kid"] != self.client.key_id or proof["iss"] != proof["sub"] or form["client_id"] != proof["iss"]
                or proof["exp"] - proof["iat"] > 60 or proof["jti"] in self.proofs or "client_secret" in form):
            return None
        self.proofs.add(proof["jti"])
        claims = jwt.decode(form["token"], options={"verify_signature": False})
        name = {"username": self.usernames[claims["sub"]]} if claims["sub"] in self.usernames else {}
        return {"active": False} if claims["jti"] in self.revoked else claims | {"active": True} | name

    def token(self, key=KEY, headers=None, **changes):
        claims = {"iss": self.issuer, "sub": "person-1", "aud": "dav-api", "jti": "t1", "iat": NOW - 10, "exp": NOW + 290,
                  "client_id": "dav-admin", "azp": "dav-admin", "scope": "openid dav.devices.manage",
                  "auth_time": NOW - 60} | changes
        claims = {name: value for name, value in claims.items() if value is not None}
        # PyJWT refuses to write some of the wrong claims that a test needs.
        raw = json.dumps(claims).encode()
        algorithm = (headers or {}).pop("alg", "RS256") if headers else "RS256"
        return jwt.api_jws.encode(raw, key, algorithm, {"typ": "at+jwt", "kid": "one"} | (headers or {}))
