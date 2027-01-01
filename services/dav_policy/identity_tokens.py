# SPDX-License-Identifier: GPL-3.0-or-later
"""Check an access token of GoreeCloud Identity, with Identity itself.

This follows Identity's profile for services, docs/SERVICE-ACCESS-TOKENS.md in
GoreeCloud/identity, and the order of checks in its Go module. PyJWT and
cryptography do all signature work. Device passwords are personal data, so
every token is also checked online: a revoked one, a signed-out person or a
disabled account is refused at once, and so is everyone while Identity does
not answer.

A valid token says who is calling. Whether that person has an account in DAV
is decided elsewhere. Only tokens of people are accepted, never of services.
"""
from base64 import urlsafe_b64encode
from dataclasses import dataclass, replace
from hashlib import sha256
import http.client
import json
import os
import secrets
import ssl
import stat
from threading import BoundedSemaphore, Lock
import time
from urllib.parse import urlencode, urlsplit

from cryptography.hazmat.primitives.asymmetric.ec import SECP256R1, EllipticCurvePrivateKey
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
import jwt

# Fixed by the profile.
MAX_LIFETIME = 300
TOLERANCE = 5
MAX_TOKEN = 8192
KEY_CACHE = 300
KEY_COOLDOWN = 30
# Our own bounds, the same as in Identity's Go module.
TIMEOUT = 5
MAX_ANSWER = 64 * 1024
BURST, RATE, OPEN = 60, 20, 32


class Denied(Exception):
    """The only answer for a refused token. reason is a fixed word for the log."""

    STATUS = {"invalid_token": 401, "insufficient_scope": 403, "temporarily_unavailable": 503}

    def __init__(self, code, reason):
        super().__init__(code)
        self.code, self.reason, self.status = code, reason, self.STATUS[code]


@dataclass(frozen=True)
class Person:
    """issuer and subject together identify a person; nothing else does.

    username is what Identity calls the person right now. People can change it
    themselves, so it is for showing only.
    """

    issuer: str
    subject: str
    client_id: str
    signed_in_at: int
    username: str | None = None


def _refuse(reason):
    return Denied("invalid_token", reason)


def _number(value):
    return type(value) is int and 0 <= value < 2**53


class ClientKey:
    """DAV's own P-256 key. Identity knows only the public half."""

    def __init__(self, private):
        if not isinstance(private, EllipticCurvePrivateKey) or not isinstance(private.curve, SECP256R1):
            raise ValueError("unusable client key")
        self._private = private
        point = private.public_key().public_numbers()
        x, y = (urlsafe_b64encode(n.to_bytes(32, "big")).rstrip(b"=").decode() for n in (point.x, point.y))
        # RFC 7638: these members, in this order, without spaces.
        self.public = {"crv": "P-256", "kty": "EC", "x": x, "y": y}
        thumbprint = sha256(json.dumps(self.public, separators=(",", ":")).encode()).digest()
        self.key_id = urlsafe_b64encode(thumbprint).rstrip(b"=").decode()

    @classmethod
    def load(cls, path):
        """Read a PKCS #8 PEM file that only its owner can read."""
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with open(fd, "rb") as file:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid():
                    raise ValueError
                raw = file.read(4097)
                if len(raw) > 4096:
                    raise ValueError
                return cls(load_pem_private_key(raw, password=None))
        except Exception:
            # Without the cause, which could quote the file.
            raise ValueError("unusable client key") from None

    def proof(self, client_id, issuer, now):
        """Says once, to one issuer, that DAV holds the key (RFC 7523)."""
        return jwt.encode({"iss": client_id, "sub": client_id, "aud": issuer, "jti": secrets.token_urlsafe(24),
                           "iat": now, "exp": now + 60}, self._private, "ES256", {"kid": self.key_id})


class _Remote:
    """Requests to one issuer over verified TLS, bounded and without redirects."""

    def __init__(self, issuer, context):
        at = urlsplit(issuer)
        if (at.scheme != "https" or not at.hostname or at.username is not None or at.query or at.fragment
                or issuer.endswith("/")):
            raise ValueError("invalid issuer")
        self._issuer, self._at, self._context = issuer, at, context or ssl.create_default_context()
        self._context.minimum_version = max(self._context.minimum_version, ssl.TLSVersion.TLSv1_2)
        if self._context.verify_mode != ssl.CERT_REQUIRED or not self._context.check_hostname:
            raise ValueError("certificates must be checked")

    def path(self, url):
        """The path of an endpoint, which must belong to this issuer."""
        at = urlsplit(url) if type(url) is str else None
        if (at is None or (at.scheme, at.netloc) != ("https", self._at.netloc) or at.query or at.fragment
                or not at.path.startswith(self._at.path + "/") or ".." in at.path):
            raise ValueError("invalid issuer metadata")
        return at.path

    def json(self, path, form=None):
        status, result = self.ask(path, form)
        if status != 200 or result is None:
            raise OSError("unusable answer")
        return result

    def ask(self, path, form=None):
        """The status, and the JSON in the answer or None. An error can carry an answer too."""
        connection = http.client.HTTPSConnection(self._at.hostname, self._at.port, timeout=TIMEOUT, context=self._context)
        try:
            headers = {"Accept": "application/json"}
            if form is not None:
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            connection.request("GET" if form is None else "POST", path, None if form is None else urlencode(form), headers)
            answer = connection.getresponse()
            body = answer.read(MAX_ANSWER + 1)
            kind = answer.headers.get_content_type()
            if len(body) > MAX_ANSWER or kind not in ("application/json", "application/jwk-set+json"):
                return answer.status, None
            result = json.loads(body)
            return answer.status, result if type(result) is dict else None
        finally:
            connection.close()


class _Limit:
    """Keeps one person from using up Identity for everyone else."""

    def __init__(self):
        self._open, self._lock, self._left = BoundedSemaphore(OPEN), Lock(), {}

    def enter(self, subject, now):
        if not self._open.acquire(blocking=False):
            return False
        with self._lock:
            if len(self._left) > 1024:
                self._left = {s: (n, at) for s, (n, at) in self._left.items() if n + (now - at) * RATE < BURST}
            count, at = self._left.get(subject, (BURST, now))
            count = min(BURST, count + max(0, now - at) * RATE)
            allowed = count >= 1
            self._left[subject] = count - allowed, now
        if not allowed:
            self._open.release()
        return allowed

    def leave(self):
        self._open.release()


class IdentityVerifier:
    """Trusts exactly one issuer and answers for exactly one audience.

    Nothing is asked before the first token arrives, so that calendars keep
    working while Identity is down.
    """

    def __init__(self, *, issuer, audience, key, clients, context=None, clock=time.time):
        if (not isinstance(key, ClientKey) or type(audience) is not str or not audience
                or not clients or any(type(c) is not str or not c for c in clients)):
            raise ValueError("invalid identity configuration")
        self._remote = _Remote(issuer, context)
        self._issuer, self._audience, self._key = issuer, audience, key
        self._clients, self._clock, self._limit = frozenset(clients), clock, _Limit()
        self._keys_path = self._check_path = None
        self._lock, self._keys, self._fetched, self._failed = Lock(), None, 0, None

    @property
    def issuer(self):
        return self._issuer

    @property
    def remote(self):
        return self._remote

    def metadata(self):
        metadata = self._remote.json(urlsplit(self._issuer).path + "/.well-known/openid-configuration")
        if metadata.get("issuer") != self._issuer:
            raise ValueError("invalid issuer metadata")
        return metadata

    def id_claims(self, token):
        """What an ID token of this issuer says. For whom it is and when it was made is for the caller to check."""
        return self._signed(token, "JWT")

    def person(self, token, scope):
        """Return who is calling, or raise Denied."""
        claims = self._signed(token)
        person = self._check(claims, scope)
        now = self._clock()
        if not self._limit.enter(person.subject, now):
            raise Denied("temporarily_unavailable", "busy")
        try:
            live = self._remote.json(self._check_path, {
                "token": token, "token_type_hint": "access_token", "client_id": self._audience,
                "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                "client_assertion": self._key.proof(self._audience, self._issuer, int(now))})
        except Exception:
            raise Denied("temporarily_unavailable", "introspection") from None
        finally:
            self._limit.leave()
        if live.get("active") is not True:
            raise _refuse("inactive")
        if any(live.get(name) != claims[name] for name in ("iss", "sub", "client_id", "jti")):
            raise _refuse("introspection_mismatch")
        if scope not in str(live.get("scope", "")).split(" "):
            raise Denied("insufficient_scope", "scope")
        name = live.get("username")
        return replace(person, username=name if type(name) is str else None)

    def _signed(self, token, kind="at+jwt"):
        if type(token) is not str or not 0 < len(token) <= MAX_TOKEN:
            raise _refuse("size")
        try:
            header = jwt.get_unverified_header(token)
            early = jwt.decode(token, options={"verify_signature": False})
        except Exception:
            raise _refuse("format") from None
        if header.get("alg") != "RS256" or "crit" in header:
            raise _refuse("format")
        # Neither kind may stand in for the other.
        if header.get("typ") != kind:
            raise _refuse("type")
        # Only a token of our issuer may cause a request.
        if early.get("iss") != self._issuer:
            raise _refuse("issuer")
        key_id = header.get("kid")
        key = self._public_key(key_id) if type(key_id) is str and key_id else None
        if key is None:
            raise _refuse("key")
        try:
            # The claims are checked below, by the profile's own rules.
            return jwt.decode(token, key, algorithms=["RS256"], options={
                "verify_exp": False, "verify_nbf": False, "verify_iat": False, "verify_aud": False,
                "verify_iss": False, "verify_sub": False, "verify_jti": False})
        except Exception:
            raise _refuse("signature") from None

    def _check(self, claims, scope):
        audience, now = claims.get("aud"), self._clock()
        if audience != self._audience and audience != [self._audience]:
            raise _refuse("audience")
        issued, expires = claims.get("iat"), claims.get("exp")
        if not _number(issued) or not _number(expires) or "nbf" in claims and not _number(claims["nbf"]):
            raise _refuse("time")
        if max(issued, claims.get("nbf", 0)) > now + TOLERANCE:
            raise _refuse("not_yet_valid")
        if now >= expires + TOLERANCE or now - issued > MAX_LIFETIME + TOLERANCE:
            raise _refuse("expired")
        if expires - issued > MAX_LIFETIME:
            raise _refuse("lifetime")
        if any(type(claims.get(name)) is not str or not claims[name] for name in ("sub", "jti", "scope", "client_id")):
            raise _refuse("claims")
        # Bound and exchanged tokens need checks that the profile does not have yet.
        if claims.keys() & {"cnf", "act", "may_act"}:
            raise _refuse("unsupported")
        if claims["client_id"] != claims.get("azp"):
            raise _refuse("client_mismatch")
        if claims["client_id"] not in self._clients:
            raise _refuse("unregistered_client")
        # Only a person's sign-in has an authentication time.
        if not _number(claims.get("auth_time")):
            raise _refuse("caller_type")
        if scope not in claims["scope"].split(" "):
            raise Denied("insufficient_scope", "scope")
        return Person(self._issuer, claims["sub"], claims["client_id"], claims["auth_time"])

    def _find_endpoints(self):
        metadata = self.metadata()
        self._check_path = self._remote.path(metadata.get("introspection_endpoint"))
        self._keys_path = self._remote.path(metadata.get("jwks_uri"))

    def _public_key(self, key_id):
        """None when the issuer does not publish the key. Old keys are never used."""
        with self._lock:
            now = self._clock()
            age = None if self._keys is None else now - self._fetched
            if age is not None and 0 <= age < KEY_CACHE:
                if key_id in self._keys:
                    return self._keys[key_id]
                if age < KEY_COOLDOWN:
                    return None
            # A stream of bad tokens must not turn an outage into a flood.
            if self._failed is not None and 0 <= now - self._failed < 1:
                raise Denied("temporarily_unavailable", "keys")
            try:
                if self._keys_path is None:
                    self._find_endpoints()
                published = self._remote.json(self._keys_path)["keys"]
                self._keys, self._fetched, self._failed = _usable(published), now, None
            except Exception:
                self._failed = now
                raise Denied("temporarily_unavailable", "keys") from None
            return self._keys.get(key_id)


def _usable(published):
    """RS256 signing keys of at least 2048 bits. A key ID used twice selects nothing."""
    found, seen = {}, set()
    for entry in published:
        key_id = entry.get("kid")
        if type(key_id) is not str or not key_id:
            continue
        if key_id in seen:
            found.pop(key_id, None)
            continue
        seen.add(key_id)
        if entry.get("kty") != "RSA" or entry.get("use") != "sig" or entry.get("alg", "RS256") != "RS256":
            continue
        try:
            key = jwt.PyJWK.from_dict(entry, "RS256").key
        except Exception:
            continue
        if isinstance(key, RSAPublicKey) and key.key_size >= 2048:
            found[key_id] = key
    return found
