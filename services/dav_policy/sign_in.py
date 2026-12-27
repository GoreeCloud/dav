# SPDX-License-Identifier: GPL-3.0-or-later
"""Sign a person in with GoreeCloud Identity, for a page that this server shows.

OpenID Connect with an authorization code, PKCE, state and nonce. The page
has a key of its own at Identity, so that a stolen code is of no use. All
tokens stay on this server. A browser gets neither tokens nor the key.
"""
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from hashlib import sha256
import secrets
from urllib.parse import urlencode, urlsplit

from .identity_tokens import MAX_LIFETIME, TOLERANCE, ClientKey, Denied, IdentityVerifier

MAX_TEXT = 200


class NotSignedIn(Exception):
    """reason is a fixed word for the log. gone means that asking again does not help."""

    def __init__(self, reason, gone=True):
        super().__init__(reason)
        self.reason, self.gone = reason, gone


@dataclass(frozen=True)
class Start:
    """What must come back unchanged. It stays on the server."""

    state: str
    nonce: str
    verifier: str
    fresh: bool


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str | None
    ends: int
    subject: str | None = None
    profile: tuple = ()     # only for showing whose account this is


class SignIn:
    def __init__(self, verifier, key, client_id, scope, back):
        if not isinstance(verifier, IdentityVerifier) or not isinstance(key, ClientKey) or urlsplit(back).scheme != "https":
            raise ValueError("invalid configuration")
        self._verifier, self._key, self._client, self._scope, self._back = verifier, key, client_id, scope, back
        self._found = None

    @property
    def origin(self):
        """Where the browser is sent."""
        at = urlsplit(self._verifier.issuer)
        return f"{at.scheme}://{at.netloc}"

    def _endpoints(self):
        if self._found is None:
            try:
                metadata = self._verifier.metadata()
                self._found = {name: self._verifier.remote.path(metadata.get(name)) for name in
                               ("authorization_endpoint", "token_endpoint", "revocation_endpoint")}
            except Exception:
                raise NotSignedIn("metadata", gone=False) from None
        return self._found

    def start(self, *, fresh=False):
        """The address at Identity, and what to remember. fresh asks the person to prove it again."""
        begun = Start(*(secrets.token_urlsafe(32) for _ in range(3)), fresh)
        challenge = urlsafe_b64encode(sha256(begun.verifier.encode()).digest()).rstrip(b"=").decode()
        wanted = {"response_type": "code", "client_id": self._client, "redirect_uri": self._back, "scope": f"openid {self._scope}",
                  "state": begun.state, "nonce": begun.nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
        if fresh:
            wanted["prompt"] = "login"
        return self.origin + self._endpoints()["authorization_endpoint"] + "?" + urlencode(wanted), begun

    def finish(self, code, begun, now):
        answer = self._ask({"grant_type": "authorization_code", "code": code, "redirect_uri": self._back, "code_verifier": begun.verifier}, now)
        try:
            claims = self._verifier.id_claims(answer.get("id_token"))
        except Denied as denied:
            raise NotSignedIn("id_token_" + denied.reason, gone=denied.status != 503) from None
        audience, issued, signed_in = claims.get("aud"), claims.get("iat"), claims.get("auth_time")
        if audience not in (self._client, [self._client]) or claims.get("azp", self._client) != self._client:
            raise NotSignedIn("id_token_audience")
        if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), begun.nonce.encode()):
            raise NotSignedIn("id_token_nonce")
        if (type(claims.get("sub")) is not str or not claims["sub"] or any(type(n) is not int for n in (issued, signed_in, claims.get("exp")))
                or not now - 300 <= issued <= now + TOLERANCE or now >= claims["exp"] + TOLERANCE or signed_in > now + TOLERANCE):
            raise NotSignedIn("id_token_time")
        if begun.fresh and signed_in < now - 300:
            raise NotSignedIn("not_fresh")
        profile = tuple(text[:MAX_TEXT] if type(text := claims.get(name)) is str and text.isprintable() else None
                        for name in ("name", "preferred_username", "email"))
        return Tokens(*self._tokens(answer, now), claims["sub"], profile)

    def renew(self, refresh, now):
        return Tokens(*self._tokens(self._ask({"grant_type": "refresh_token", "refresh_token": refresh}, now), now))

    def end(self, refresh, now):
        """Give the sign-in back. False when Identity did not take it; then it ends there by itself."""
        try:
            return self._verifier.remote.ask(self._endpoints()["revocation_endpoint"], self._signed(
                {"token": refresh, "token_type_hint": "refresh_token"}, now))[0] == 200
        except Exception:
            return False

    @staticmethod
    def _tokens(answer, now):
        access, refresh, lives = answer.get("access_token"), answer.get("refresh_token"), answer.get("expires_in")
        if type(access) is not str or not access or refresh is not None and type(refresh) is not str or type(lives) is not int:
            raise NotSignedIn("answer")
        return access, refresh, now + max(0, min(lives, MAX_LIFETIME))

    def _signed(self, form, now):
        return form | {"client_id": self._client, "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                       "client_assertion": self._key.proof(self._client, self._verifier.issuer, int(now))}

    def _ask(self, form, now):
        path = self._endpoints()["token_endpoint"]
        try:
            status, answer = self._verifier.remote.ask(path, self._signed(form, now))
        except Exception:
            raise NotSignedIn("no_answer", gone=False) from None
        if status in (400, 401, 403):
            raise NotSignedIn("refused")
        if status != 200 or answer is None:
            raise NotSignedIn("no_answer", gone=False)
        return answer
