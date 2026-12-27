# SPDX-License-Identifier: GPL-3.0-or-later
"""The pages of DAV Admin, and the sign-in for them.

    /.goreecloud/app/                the app, for a signed-in administrator
    /.goreecloud/app/sign-in         its sign-in page; a POST goes to Identity
    /.goreecloud/app/signed-in       where Identity sends the person back to
    /.goreecloud/app/sign-out        POST
    /.goreecloud/app/api/...         the same addresses as under /.goreecloud/admin/
    /.goreecloud/app/me              whose account is open

A browser holds one random word in a cookie that no script can read. The
tokens for it are only in the memory of this server, so a restart signs
everybody out. Each request for data goes through the management interface with
the person's token, and that asks Identity every time.

The files of the page carry a fingerprint in their address. A new version
therefore arrives completely or not at all. The service worker keeps only the
page that says that the server cannot be reached.
"""
from dataclasses import dataclass, field
from hashlib import sha256
from http.cookies import CookieError, SimpleCookie
import json
from pathlib import Path
import secrets
from threading import Lock
import time
from urllib.parse import parse_qs

from .admin_api import APP, PATH as API, SCOPE
from .device_api import People
from .identity_tokens import Denied, IdentityVerifier
from .sign_in import NotSignedIn, SignIn

HOME = "/.goreecloud/app/"
BACK = HOME + "signed-in"
COOKIE, START = "__Host-dav-admin", "__Host-dav-admin-start"
IDLE, LONGEST, WAIT = 1800, 12 * 3600, 600
MAX_SESSIONS, MAX_STARTS = 50, 200
FILES = Path(__file__).with_name("page")
KINDS = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
         ".png": "image/png", ".ico": "image/x-icon", ".woff2": "font/woff2", ".webmanifest": "application/manifest+json"}
# What the sign-in page may say. The address only carries the word.
WORDS = {"out": "You are signed out.", "ended": "Please sign in again. The last time was a while ago.",
         "not-yours": "This account does not run this server. Ask the person who does.",
         "failed": "That did not work. Please try again.", "busy": "GoreeCloud Identity does not answer right now. Please try again in a moment."}


@dataclass
class _Session:
    actor: str
    profile: tuple
    signed_in_at: int
    access: str
    refresh: str | None
    ends: int
    began: int
    used: int
    lock: Lock = field(default_factory=Lock)


def _name(word):
    # Whoever sees a list of these cannot open a session with it.
    return sha256(word.encode()).digest()


class Files:
    """The page as one version. Its fingerprint covers every file."""

    def __init__(self, folder=FILES):
        self._files = {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix in KINDS}
        self.version = sha256(b"".join(sha256(name.encode() + b"\0" + data).digest() for name, data in self._files.items())).hexdigest()[:16]

    def get(self, name):
        """The file and its kind, or None. The texts among them learn the version."""
        data = self._files.get(name)
        if data is None:
            return None
        kind = KINDS[Path(name).suffix]
        if kind.startswith("text/") or name.endswith(".webmanifest"):
            data = data.replace(b"{{version}}", self.version.encode())
        return data, kind


class AdminPage:
    """WSGI application in front of the others. address is what people type, such as https://dav.example.org"""

    def __init__(self, app, sign_in, verifier, people, administrators, address, *, files=None, clock=lambda: int(time.time()), log=lambda word: None):
        if not isinstance(sign_in, SignIn) or not isinstance(people, People) or not isinstance(verifier, IdentityVerifier) or not administrators:
            raise ValueError("invalid configuration")
        self._app, self._sign_in, self._verifier, self._people, self._administrators = app, sign_in, verifier, people, frozenset(administrators)
        self._address, self._files, self._clock, self._log = address, files or Files(), clock, log
        self._sessions, self._starts, self._lock = {}, {}, Lock()
        self._rules = [
            ("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; "
             f"manifest-src 'self'; worker-src 'self'; form-action 'self' {sign_in.origin}; base-uri 'none'; frame-ancestors 'none'"),
            ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "same-origin"),
            ("Cross-Origin-Opener-Policy", "same-origin"), ("Cross-Origin-Resource-Policy", "same-origin"),
            ("Permissions-Policy", "camera=(), geolocation=(), microphone=(), payment=(), usb=()")]

    def __call__(self, environ, start_response):
        path, method = environ.get("PATH_INFO", ""), environ["REQUEST_METHOD"]
        if path + "/" == HOME or path == "/" and method == "GET" and "text/html" in environ.get("HTTP_ACCEPT", ""):
            return self._send(start_response, 303, to=HOME)
        if path == "/favicon.ico" and method == "GET":
            return self._file(start_response, "icons/favicon.ico", "public, max-age=86400")
        if not path.startswith(HOME):
            return self._app(environ, start_response)
        try:
            return self._answer(environ, start_response, method, path.removeprefix(HOME))
        except Exception as problem:
            # Say nothing about the cause to the browser.
            self._log("failed: " + type(problem).__name__)
            return self._json(start_response, 500, {"error": "server_error"})

    def _answer(self, environ, start_response, method, rest):
        if rest.startswith("api/") or rest == "me":
            return self._data(environ, start_response, rest)
        get = {"": self._home, "sign-in": self._sign_in_page, "signed-in": self._signed_in}
        post = {"sign-in": self._begin, "sign-out": self._sign_out}
        if method == "GET" and rest in get:
            return get[rest](environ, start_response)
        if method == "POST" and rest in post:
            if not self._own_page(environ):
                self._log("not from the own page")
                return self._json(start_response, 403, {"error": "wrong_origin"})
            return post[rest](environ, start_response)
        if rest in get or rest in post:
            return self._json(start_response, 405, {"error": "method_not_allowed"})
        if method == "GET" and rest in ("sw.js", "app.webmanifest", "offline"):
            return self._file(start_response, rest + ".html" if rest == "offline" else rest, "no-cache")
        version, _, name = rest.removeprefix("files/").partition("/")
        # Another version is never served in the place of the one that a page asks for.
        if method == "GET" and rest.startswith("files/") and version == self._files.version and not name.endswith(".html"):
            return self._file(start_response, name, "public, max-age=31536000, immutable")
        return self._json(start_response, 404, {"error": "not_found"})

    # Pages

    def _home(self, environ, start_response):
        if self._session(environ) is None:
            return self._send(start_response, 303, to=HOME + "sign-in")
        return self._file(start_response, "app.html", "no-store")

    def _sign_in_page(self, environ, start_response):
        if self._session(environ) is not None:
            return self._send(start_response, 303, to=HOME)
        word = parse_qs(environ.get("QUERY_STRING", "")).get("why", [""])[0]
        page, kind = self._files.get("sign-in.html")
        said = f'<p class="said" role="status">{WORDS[word]}</p>' if word in WORDS else ""
        return self._send(start_response, 200, page.replace(b"{{said}}", said.encode()), kind)

    # Signing in and out

    def _begin(self, environ, start_response):
        now, fresh = self._clock(), parse_qs(self._form(environ)).get("again") == ["yes"]
        try:
            address, begun = self._sign_in.start(fresh=fresh)
        except NotSignedIn as problem:
            self._log("sign-in: " + problem.reason)
            return self._send(start_response, 303, to=HOME + "sign-in?why=busy")
        word = secrets.token_urlsafe(32)
        with self._lock:
            self._starts = {k: v for k, v in self._starts.items() if now < v[1]}
            while len(self._starts) >= MAX_STARTS:
                self._starts.pop(next(iter(self._starts)))
            self._starts[_name(word)] = begun, now + WAIT
        return self._send(start_response, 303, to=address, cookies=[(START, word, WAIT)])

    def _signed_in(self, environ, start_response):
        now, given = self._clock(), {k: v[0] for k, v in parse_qs(environ.get("QUERY_STRING", "")).items() if len(v) == 1}
        with self._lock:
            # Works once, whatever comes of it.
            begun, until = self._starts.pop(_name(self._cookie(environ, START)), (None, 0))

        def back(word):
            return self._send(start_response, 303, to=HOME + "sign-in?why=" + word, cookies=[(START, "", 0)])
        if (begun is None or now >= until or not secrets.compare_digest(given.get("state", "").encode(), begun.state.encode())
                or given.get("iss", self._verifier.issuer) != self._verifier.issuer or not given.get("code")):
            self._log("sign-in: stopped")
            return back("failed")
        try:
            tokens = self._sign_in.finish(given["code"], begun, now)
            person = self._verifier.person(tokens.access, SCOPE)
        except NotSignedIn as problem:
            self._log("sign-in: " + problem.reason)
            return back("failed" if problem.gone else "busy")
        except Denied as denied:
            self._log("sign-in: " + denied.reason)
            return back("busy" if denied.status == 503 else "failed")
        actor = self._people.actor(person.issuer, person.subject)
        if person.subject != tokens.subject or person.client_id != APP or actor not in self._administrators:
            if tokens.refresh:
                self._sign_in.end(tokens.refresh, now)
            self._log("sign-in: not an administrator")
            return back("not-yours")
        # Whoever signs in again gets a new word, and the old one ends.
        self._drop(self._cookie(environ, COOKIE), now)
        word = secrets.token_urlsafe(32)
        with self._lock:
            while len(self._sessions) >= MAX_SESSIONS:
                self._sessions.pop(min(self._sessions, key=lambda k: self._sessions[k].used))
            self._sessions[_name(word)] = _Session(actor, tokens.profile, person.signed_in_at, tokens.access, tokens.refresh, tokens.ends, now, now)
        return self._send(start_response, 303, to=HOME, cookies=[(START, "", 0), (COOKIE, word, None)])

    def _sign_out(self, environ, start_response):
        self._drop(self._cookie(environ, COOKIE), self._clock())
        return self._send(start_response, 303, to=HOME + "sign-in?why=out", cookies=[(COOKIE, "", 0)])

    def _drop(self, word, now):
        with self._lock:
            session = self._sessions.pop(_name(word), None)
        if session is not None and session.refresh and not self._sign_in.end(session.refresh, now):
            self._log("sign-out: Identity did not take it back")

    # Data

    def _data(self, environ, start_response, rest):
        # A page of somebody else cannot send this header, and without it nothing is answered.
        if environ.get("HTTP_X_DAV_ADMIN") != "1" or not self._own_page(environ, always=environ["REQUEST_METHOD"] != "GET"):
            return self._json(start_response, 403, {"error": "wrong_origin"})
        session = self._session(environ)
        if session is None:
            return self._json(start_response, 401, {"error": "signed_out"})
        if rest == "me":
            if environ["REQUEST_METHOD"] != "GET":
                return self._json(start_response, 405, {"error": "method_not_allowed"})
            name, account, email = session.profile
            return self._json(start_response, 200, {"id": session.actor, "name": name, "account": account, "email": email, "signed_in_at": session.signed_in_at,
                                                    "version": self._files.version, "account_page": self._verifier.issuer + "/account"})
        try:
            token = self._token(session)
        except NotSignedIn as problem:
            self._log("session: " + problem.reason)
            if not problem.gone:
                return self._json(start_response, 503, {"error": "temporarily_unavailable"})
            self._drop(self._cookie(environ, COOKIE), self._clock())
            return self._json(start_response, 401, {"error": "signed_out"})
        inner = {k: v for k, v in environ.items() if k not in ("HTTP_COOKIE", "HTTP_X_DAV_ADMIN")}
        inner |= {"PATH_INFO": API + rest.removeprefix("api/"), "HTTP_AUTHORIZATION": "Bearer " + token}
        seen = []

        def started(status, headers, problem=None):
            seen.append(status)
            names = {name for name, _ in headers}
            start_response(status, headers + [rule for rule in self._rules if rule[0] not in names])
        answer = self._app(inner, started)
        if seen[0].startswith("401") and b"insufficient_user_authentication" not in b"".join(answer):
            # Identity ended this sign-in, so it ends here too.
            self._drop(self._cookie(environ, COOKIE), self._clock())
        return answer

    def _token(self, session):
        now = self._clock()
        with session.lock:
            if now >= session.ends - 30:
                if session.refresh is None:
                    raise NotSignedIn("no_refresh")
                new = self._sign_in.renew(session.refresh, now)
                session.access, session.refresh, session.ends = new.access, new.refresh or session.refresh, new.ends
            return session.access

    def _session(self, environ):
        now, name = self._clock(), _name(self._cookie(environ, COOKIE))
        with self._lock:
            session = self._sessions.get(name)
            if session is None:
                return None
            if now - session.used >= IDLE or now - session.began >= LONGEST:
                self._sessions.pop(name)
                return None
            session.used = now
            return session

    # Requests and answers

    def _own_page(self, environ, always=True):
        """Whether our own page sent this. Browsers always say so for a change."""
        origin = environ.get("HTTP_ORIGIN")
        return (origin == self._address or origin is None and not always) and environ.get("HTTP_SEC_FETCH_SITE", "same-origin") == "same-origin"

    @staticmethod
    def _cookie(environ, name):
        try:
            found = SimpleCookie(environ.get("HTTP_COOKIE", "")).get(name)
        except CookieError:
            return ""
        return found.value if found else ""

    @staticmethod
    def _form(environ):
        try:
            size = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            return ""
        return environ["wsgi.input"].read(size).decode("ascii", "replace") if 0 < size <= 1024 else ""

    def _file(self, start_response, name, keep):
        found = self._files.get(name)
        if found is None:
            return self._json(start_response, 404, {"error": "not_found"})
        return self._send(start_response, 200, *found, keep=keep)

    def _json(self, start_response, status, body):
        return self._send(start_response, status, json.dumps(body, separators=(",", ":")).encode(), "application/json")

    def _send(self, start_response, status, body=b"", kind=None, *, keep="no-store", to=None, cookies=()):
        words = {200: "OK", 303: "See Other", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
                 500: "Internal Server Error", 503: "Service Unavailable"}
        headers = [("Content-Length", str(len(body))), ("Cache-Control", keep), *self._rules]
        if kind:
            headers.append(("Content-Type", kind))
        if to:
            headers.append(("Location", to))
        for name, word, seconds in cookies:
            until = "" if seconds is None else f"; Max-Age={seconds}"
            headers.append(("Set-Cookie", f"{name}={word}; Path=/; Secure; HttpOnly; SameSite=Lax{until}"))
        start_response(f"{status} {words[status]}", headers)
        return [body]
