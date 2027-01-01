# SPDX-License-Identifier: GPL-3.0-or-later
"""People manage the passwords of their own devices here, over HTTP and JSON.

    GET    /.goreecloud/devices        list one's own devices
    POST   /.goreecloud/devices        {"name", "access": "read" or "full", "days"}
    DELETE /.goreecloud/devices/<id>   withdraw one

A device looks after its own password with that password (Basic). This also
works without Identity, so that signing out on a phone really shuts it out:

    GET    /.goreecloud/device         whose it is, and until when it works
    DELETE /.goreecloud/device         withdraw it

The same password also answers whose the calendars are, and who changed an
entry last, as far as the person may read them. See whose.py:

    GET    /.goreecloud/places
    GET    /.goreecloud/last-change/<address of the entry>

An app learns here where people sign in (RFC 9728). Anyone may read it:

    GET    /.well-known/oauth-protected-resource

Every request for /.goreecloud/devices needs a person's access token from GoreeCloud Identity with the
scope dav.devices.manage, which Identity confirms each time. The person must
have been linked to an account in DAV by an administrator. DAV never makes an
account by itself. Where somebody manages DAV with DAV Admin, it remembers that
a person without an account signed in, so that an administrator can let them in.
The person gets the same answer as before and can do nothing more.

A new device password lasts longer than a sign-in, so making one also needs a
sign-in within the last five minutes. Withdrawing does not, so that a lost
phone can be shut out quickly.

Everything else is passed on to the calendar server.
"""
from base64 import b64decode
from contextlib import closing
from hashlib import sha256
import json
import re
import sqlite3
import time

from .device_keys import FULL, READ, DeviceKeys, _NAME
from .identifiers import validate_identifier
from .identity_tokens import Denied, IdentityVerifier

SCOPE = "dav.devices.manage"
PATH = "/.goreecloud/devices"
OWN = "/.goreecloud/device"
PLACES = "/.goreecloud/places"
LAST = "/.goreecloud/last-change"
ABOUT = "/.well-known/oauth-protected-resource"
FRESH = 300
MAX_BODY = 4096
MAX_DAYS = 366
MAX_DEVICES = 20
MAX_WAITING = 50
MAX_USERNAME = 255
WAITING = 30 * 86400
HOUR = 3600
_ACCESS = {"read": READ, "full": FULL}
_ONE = re.compile(re.escape(PATH) + r"/([0-9a-f]{16})")
_STATUS = {200: "OK", 201: "Created", 204: "No Content", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
           404: "Not Found", 405: "Method Not Allowed", 409: "Conflict", 413: "Content Too Large",
           415: "Unsupported Media Type", 500: "Internal Server Error", 503: "Service Unavailable"}


class People:
    """Which person at Identity uses which account in DAV. One for one."""

    def __init__(self, journal):
        DeviceKeys(journal)  # Checks the journal.
        self._journal = journal

    @staticmethod
    def _id(issuer, subject):
        if any(type(v) is not str or not v or len(v) > 1024 or "\0" in v for v in (issuer, subject)):
            raise ValueError("invalid person")
        return sha256(f"{issuer}\0{subject}".encode()).hexdigest()

    def link(self, issuer, subject, actor):
        """For an administrator on this computer. No request leads here."""
        person = self._id(issuer, subject)
        if type(actor) is not str or not _NAME.fullmatch(actor):
            raise ValueError("invalid name")
        with closing(self._journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            rows = dict(db.execute("SELECT person,payload FROM identity_links"))
            if person in rows or actor in (self._open(p, stored) for p, stored in rows.items()):
                raise ValueError("already linked")
            stored = self._journal.codec.seal(("identity-link", person), actor.encode("ascii"))
            self._journal._check_capacity(db, self._journal._stored_bytes(db), stored)
            self._put_in(db, person, stored)

    @staticmethod
    def _put_in(db, person, stored):
        db.execute("INSERT INTO identity_links VALUES (?,?)", (person, stored))
        for table in ("identity_waiting", "identity_former"):
            db.execute(f"DELETE FROM {table} WHERE person=?", (person,))

    def _take_out(self, db, person, stored):
        """Whoever comes back gets the same account again, and nobody else gets it."""
        former = self._journal.codec.seal(("identity-former", person), self._open(person, stored).encode("ascii"))
        db.execute("DELETE FROM identity_links WHERE person=?", (person,))
        db.execute("INSERT INTO identity_former VALUES (?,?) ON CONFLICT(person) DO UPDATE SET payload=excluded.payload", (person, former))

    def unlink(self, issuer, subject):
        person = self._id(issuer, subject)
        with closing(self._journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM identity_links WHERE person=?", (person,)).fetchone()
            if row is None:
                raise KeyError("person not linked")
            self._take_out(db, person, row[0])

    def unlink_actor(self, actor):
        """True when someone was linked to this account."""
        with closing(self._journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for person, stored in db.execute("SELECT person,payload FROM identity_links").fetchall():
                if self._open(person, stored) == actor:
                    self._take_out(db, person, stored)
                    return True
        return False

    # Somebody at the door

    def knock(self, issuer, subject, username, *, now):
        """Note that this person signed in without an account here. False when there is no room for more."""
        person = self._id(issuer, subject)
        if len(validate_identifier(username)) > MAX_USERNAME:
            raise ValueError("invalid name")
        with closing(self._journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM identity_links WHERE person=?", (person,)).fetchone():
                return True
            waits = {p: self._wait(p, stored) for p, stored in db.execute("SELECT person,payload FROM identity_waiting")}
            for other in [p for p, wait in waits.items() if now - wait["last"] >= WAITING]:
                db.execute("DELETE FROM identity_waiting WHERE person=?", (other,))
                del waits[other]
            known = waits.get(person)
            if known is None and len(waits) >= MAX_WAITING:
                return False
            # An app that tries again and again does not write each time.
            if known is not None and known["name"] == username and 0 <= now - known["last"] < HOUR:
                return True
            wait = {"first": now, "first_name": username} | (known or {}) | {"last": now, "name": username}
            stored = self._journal.codec.seal(("identity-waiting", person), json.dumps(wait).encode("ascii"))
            self._journal._check_capacity(db, self._journal._stored_bytes(db), stored)
            db.execute("INSERT INTO identity_waiting VALUES (?,?) ON CONFLICT(person) DO UPDATE SET payload=excluded.payload", (person, stored))
        return True

    def waiting(self, *, now):
        """Who knocked in the last thirty days, the first one first.

        called_before is there when somebody changed the username while waiting,
        and account when this very person used DAV before.
        """
        with closing(self._journal._connect()) as db:
            waits = {p: self._wait(p, stored) for p, stored in db.execute("SELECT person,payload FROM identity_waiting")}
            former = self._formers(db)
        return [{"id": p, "username": w["name"], "called_before": None if w["first_name"] == w["name"] else w["first_name"],
                 "since": w["first"], "last": w["last"], "account": former.get(p)}
                for p, w in sorted(waits.items(), key=lambda one: (one[1]["first"], one[0])) if now - w["last"] < WAITING]

    def let_in(self, person, actor):
        """Link somebody who waits. All of it happens or nothing."""
        if type(actor) is not str or not _NAME.fullmatch(actor):
            raise ValueError("invalid name")
        with closing(self._journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM identity_waiting WHERE person=?", (person,)).fetchone() is None:
                raise KeyError("nobody waits")
            if any(self._open(p, stored) == actor for p, stored in db.execute("SELECT person,payload FROM identity_links")):
                raise ValueError("already linked")
            if any(account == actor for other, account in self._formers(db).items() if other != person):
                raise ValueError("account of somebody else")
            stored = self._journal.codec.seal(("identity-link", person), actor.encode("ascii"))
            self._journal._check_capacity(db, self._journal._stored_bytes(db), stored)
            self._put_in(db, person, stored)

    def turn_away(self, person):
        """Not now. Whoever signs in again knocks again."""
        with closing(self._journal._connect()) as db, db:
            if not db.execute("DELETE FROM identity_waiting WHERE person=?", (person,)).rowcount:
                raise KeyError("nobody waits")

    def former(self):
        """Accounts that somebody used before, and that wait for that person."""
        with closing(self._journal._connect()) as db:
            return set(self._formers(db).values())

    def _formers(self, db):
        return {p: self._journal.codec.open(("identity-former", p), stored).decode("ascii")
                for p, stored in db.execute("SELECT person,payload FROM identity_former")}

    def _wait(self, person, stored):
        return json.loads(self._journal.codec.open(("identity-waiting", person), stored))

    def actors(self):
        """Every account that somebody at Identity is linked to."""
        with closing(self._journal._connect()) as db:
            return sorted(self._open(*row) for row in db.execute("SELECT person,payload FROM identity_links"))

    def actor(self, issuer, subject):
        person = self._id(issuer, subject)
        with closing(self._journal._connect()) as db:
            row = db.execute("SELECT payload FROM identity_links WHERE person=?", (person,)).fetchone()
        return None if row is None else self._open(person, row[0])

    def _open(self, person, stored):
        return self._journal.codec.open(("identity-link", person), stored).decode("ascii")


class Answer(Exception):
    def __init__(self, status, error=None, *headers):
        self.status, self.headers = status, headers
        self.body = None if error is None else {"error": error}


class JsonApi:
    """Answers its own addresses in JSON, and passes everything else on."""

    def __init__(self, app, verifier, log):
        self._app, self._verifier, self._log = app, verifier, log

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        if not self._ours(path):
            return self._app(environ, start_response)
        try:
            status, body = self._answer(environ["REQUEST_METHOD"], path, environ)
            headers = ()
        except Answer as answer:
            status, body, headers = answer.status, answer.body, answer.headers
        except Exception:
            # Say nothing about the cause to the caller.
            self._log("failed")
            status, body, headers = 500, {"error": "server_error"}, ()
        raw = b"" if body is None else json.dumps(body).encode("ascii")
        fixed = [("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Content-Length", str(len(raw)))]
        if raw:
            fixed.append(("Content-Type", "application/json"))
        start_response(f"{status} {_STATUS[status]}", fixed + list(headers))
        return [raw]

    @staticmethod
    def _only(method, *allowed):
        if method not in allowed:
            raise Answer(405, "method_not_allowed", ("Allow", ", ".join(allowed)))

    def _person(self, environ, scope):
        kind, _, token = environ.get("HTTP_AUTHORIZATION", "").partition(" ")
        if kind.lower() != "bearer" or not token:
            raise Answer(401, "invalid_token", ("WWW-Authenticate", "Bearer"))
        try:
            return self._verifier.person(token, scope)
        except Denied as denied:
            self._log(denied.reason)
            if denied.status == 503:
                raise Answer(503, denied.code, ("Retry-After", "5")) from None
            raise self._challenge(denied.status, denied.code,
                                  f', scope="{scope}"' if denied.status == 403 else "") from None

    @staticmethod
    def _challenge(status, error, more):
        return Answer(status, error, ("WWW-Authenticate", f'Bearer error="{error}"{more}'))

    @staticmethod
    def _json(environ, *fields, maybe=()):
        """The body: exactly these fields, and maybe some of the others. What is in them is checked later."""
        if environ.get("CONTENT_TYPE", "").partition(";")[0].strip().lower() != "application/json":
            raise Answer(415, "json_required")
        try:
            size = int(environ.get("CONTENT_LENGTH") or -1)
        except ValueError:
            size = -1
        if size > MAX_BODY:
            raise Answer(413, "too_large")
        try:
            if size < 0:
                raise ValueError
            wanted = json.loads(environ["wsgi.input"].read(size))
            if type(wanted) is not dict or not set(fields) <= wanted.keys() <= {*fields, *maybe}:
                raise ValueError
            return wanted
        except Exception:
            raise Answer(400, "invalid_request") from None


class DeviceApi(JsonApi):
    """WSGI application in front of the calendar server.

    Without a verifier nobody can sign in here, but a device still looks after
    its own password. about is the public notice for apps, or None. With a
    doorbell, whoever signs in without an account is noted for the administrator.
    """

    def __init__(self, app, keys, people, verifier=None, *, about=None, whose=None, doorbell=False, clock=lambda: int(time.time()), log=lambda word: None):
        if (not isinstance(keys, DeviceKeys) or not isinstance(people, People)
                or verifier is not None and not isinstance(verifier, IdentityVerifier)):
            raise ValueError("invalid configuration")
        super().__init__(app, verifier, log)
        self._keys, self._people, self._about, self._whose, self._doorbell, self._clock = keys, people, about, whose, doorbell, clock

    def _ours(self, path):
        return path.startswith("/.goreecloud/") or path == ABOUT

    def _answer(self, method, path, environ):
        if path == OWN:
            return self._own(method, environ)
        if self._whose is not None and (path == PLACES or path.startswith(LAST + "/")):
            self._only(method, "GET")
            now = self._clock()
            key = self._device(environ, now)
            if path == PLACES:
                return 200, {"places": self._whose.places(key, now=now)}
            if (last := self._whose.last_change(key, path[len(LAST):], now=now)) is None:
                raise Answer(404, "not_found")
            return 200, last
        if path == ABOUT and self._about is not None:
            self._only(method, "GET")
            return 200, self._about
        one = _ONE.fullmatch(path)
        if self._verifier is None or path != PATH and not one:
            raise Answer(404, "not_found")
        self._only(method, *(("DELETE",) if one else ("GET", "POST")))
        person = self._person(environ, SCOPE)
        actor = self._people.actor(person.issuer, person.subject)
        if actor is None:
            if self._doorbell:
                self._knock(person)
            raise Answer(403, "no_account")
        now = self._clock()
        own = [key for key in self._keys.list() if key.actor == actor]
        if one:
            if not any(key.key_id == one[1] for key in own):
                raise Answer(404, "not_found")
            self._keys.revoke(one[1], now=now)
            return 204, None
        if method == "GET":
            return 200, {"user": actor, "devices": [self._show(key, now) for key in own]}
        if not 0 <= now - person.signed_in_at <= FRESH:
            # RFC 9470: the app lets the person sign in again and retries.
            raise self._challenge(401, "insufficient_user_authentication", f', max_age="{FRESH}"')
        name, actions, days = self._wanted(environ)
        if sum(key.usable(now) for key in own) >= MAX_DEVICES:
            raise Answer(409, "too_many_devices")
        if any(key.device == name and key.usable(now) for key in own):
            raise Answer(409, "name_in_use")
        key, password = self._keys.issue(actor=actor, device=name, actions=actions, now=now,
                                         expires_at=now + days * 86400)
        return 201, self._show(key, now) | {"user": actor, "password": password}

    def _knock(self, person):
        """Whether this works changes nothing about the answer."""
        try:
            noted = person.username is not None and self._people.knock(person.issuer, person.subject, person.username, now=self._clock())
        except (ValueError, sqlite3.Error):
            noted = False
        if not noted:
            self._log("somebody waits and could not be noted")

    def _own(self, method, environ):
        self._only(method, "GET", "DELETE")
        now = self._clock()
        key = self._device(environ, now)
        if method == "DELETE":
            self._keys.revoke(key.key_id, now=now)
            return 204, None
        return 200, self._show(key, now) | {"user": key.actor}

    def _device(self, environ, now):
        kind, _, login = environ.get("HTTP_AUTHORIZATION", "").partition(" ")
        try:
            name, _, password = b64decode(login, validate=True).decode().partition(":") if kind.lower() == "basic" else ("", "", "")
        except ValueError:
            name = password = ""
        key = self._keys.verify(name, password, now=now)
        if key is None:
            raise Answer(401, "invalid_password", ("WWW-Authenticate", 'Basic realm="GoreeCloud DAV", charset="UTF-8"'))
        return key

    def _wanted(self, environ):
        wanted = self._json(environ, "name", "access", "days")
        name, access, days = wanted["name"], wanted["access"], wanted["days"]
        if (type(name) is not str or not _NAME.fullmatch(name) or type(days) is not int or not 1 <= days <= MAX_DAYS
                or type(access) is not str or access not in _ACCESS):
            raise Answer(400, "invalid_request")
        return name, _ACCESS[access], days

    @staticmethod
    def _show(key, now):
        return {"id": key.key_id, "name": key.device, "access": "full" if set(key.actions) == FULL else "read",
                "created_at": key.created_at, "expires_at": key.expires_at, "active": key.usable(now)}
