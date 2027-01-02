# SPDX-License-Identifier: GPL-3.0-or-later
"""The administrator of this server manages DAV here, over HTTP and JSON. DAV Admin uses it.

    GET    /.goreecloud/admin/overview                     people, places, and who may do what
    PUT    /.goreecloud/admin/access                       {"owner", "place", "person", "may", "until", "revision"}
    POST   /.goreecloud/admin/places                       {"owner", "kind", "title", "color"}
    PATCH  /.goreecloud/admin/places/<owner>/<place>       {"title"} or {"color"} or both
    GET    /.goreecloud/admin/history/<owner>/<place>/<days>
    POST   /.goreecloud/admin/go-back                      {"owner", "place", "at"} and then {"code"} too
    POST   /.goreecloud/admin/undo                         {"owner", "place", "run"} and then {"code"} too
    GET    /.goreecloud/admin/people/<person>              with their devices
    PATCH  /.goreecloud/admin/people/<person>              {"name"}
    DELETE /.goreecloud/admin/people/<person>
    DELETE /.goreecloud/admin/people/<person>/devices/<id>
    POST   /.goreecloud/admin/waiting/<id>                 {"account", "name"}: let somebody in who signed in and waits
    DELETE /.goreecloud/admin/waiting/<id>                 not now

Every request needs three things:

 - an access token from GoreeCloud Identity with the scope dav.server.manage, that
   Identity confirms at this moment, given to the app dav-admin;
 - the person behind it is linked to an account in DAV;
 - the settings on the server name this account as an administrator. No
   request can change that.

Changing something needs a sign-in within the last hour. Going back, letting a
person in and taking one out need one within five minutes. Shutting out a
device, turning somebody away or withdrawing access never waits for a new
sign-in.
"""
import re
import time

from .access import nobody
from .device_api import FRESH, JsonApi, People, Answer
from .identity_tokens import IdentityVerifier
from .management import Management, Refused

SCOPE = "dav.server.manage"
APP = "dav-admin"
PATH = "/.goreecloud/admin/"
RECENT = 3600
_NAME = r"([A-Za-z0-9][A-Za-z0-9_.-]{0,127})"
_ROUTES = tuple((name, re.compile(re.escape(PATH) + pattern), methods) for name, pattern, methods in (
    ("overview", "overview", ("GET",)), ("access", "access", ("PUT",)), ("places", "places", ("POST",)),
    ("place", f"places/{_NAME}/{_NAME}", ("PATCH",)), ("history", f"history/{_NAME}/{_NAME}/([0-9]{{1,2}})", ("GET",)),
    ("go_back", "go-back", ("POST",)), ("undo", "undo", ("POST",)), ("person", f"people/{_NAME}", ("GET", "PATCH", "DELETE")),
    ("device", f"people/{_NAME}/devices/([0-9a-f]{{16}})", ("DELETE",)), ("waiting", "waiting/([0-9a-f]{64})", ("POST", "DELETE"))))


class AdminApi(JsonApi):
    """WSGI application in front of the others. administrators are names of accounts in DAV."""

    def __init__(self, app, management, people, verifier, administrators, *, clock=lambda: int(time.time()), log=lambda word: None):
        if (not isinstance(management, Management) or not isinstance(people, People) or not isinstance(verifier, IdentityVerifier)
                or not administrators or any(type(a) is not str or not re.fullmatch(_NAME, a) for a in administrators)):
            raise ValueError("invalid configuration")
        super().__init__(app, verifier, log)
        self._management, self._people, self._administrators, self._clock = management, people, frozenset(administrators), clock

    def _ours(self, path):
        return path.startswith(PATH)

    def _answer(self, method, path, environ):
        # This thread may have served somebody's phone before. What the administrator does is no device's doing.
        nobody()
        for name, pattern, methods in _ROUTES:
            if match := pattern.fullmatch(path):
                break
        else:
            raise Answer(404, "not_found")
        self._only(method, *methods)
        person, now = self._person(environ, SCOPE), self._clock()
        you = self._people.actor(person.issuer, person.subject)
        if person.client_id != APP or you not in self._administrators:
            self._log("not an administrator")
            raise Answer(403, "not_an_administrator")

        def signed_in_within(seconds):
            if not 0 <= now - person.signed_in_at <= seconds:
                raise self._challenge(401, "insufficient_user_authentication", f', max_age="{seconds}"')
        try:
            return getattr(self, "at_" + name)(method, environ, match.groups(), you, now, signed_in_within)
        except Refused as refused:
            raise Answer(refused.status, refused.word) from None

    def at_overview(self, method, environ, parts, you, now, signed_in_within):
        return 200, self._management.overview(now=now) | {"you": you}

    def at_access(self, method, environ, parts, you, now, signed_in_within):
        wanted = self._json(environ, "owner", "place", "person", "may", "until", "revision")
        if wanted["may"] != "nothing":
            signed_in_within(RECENT)
        return 200, self._management.allow(wanted["owner"], wanted["place"], wanted["person"], wanted["may"],
                                           revision=wanted["revision"], until=wanted["until"], now=now)

    def at_places(self, method, environ, parts, you, now, signed_in_within):
        signed_in_within(RECENT)
        return 201, self._management.add_place(**self._json(environ, "owner", "kind", "title", "color"), now=now)

    def at_place(self, method, environ, parts, you, now, signed_in_within):
        signed_in_within(RECENT)
        self._management.change_place(*parts, **self._json(environ, maybe=("title", "color")))
        return 204, None

    def at_history(self, method, environ, parts, you, now, signed_in_within):
        return 200, self._management.history(parts[0], parts[1], days=int(parts[2]), now=now)

    def at_go_back(self, method, environ, parts, you, now, signed_in_within):
        wanted = self._json(environ, "owner", "place", "at", maybe=("code",))
        if "code" in wanted:
            signed_in_within(FRESH)
        return 200, self._management.go_back(wanted["owner"], wanted["place"], wanted["at"], code=wanted.get("code"), now=now)

    def at_undo(self, method, environ, parts, you, now, signed_in_within):
        wanted = self._json(environ, "owner", "place", "run", maybe=("code",))
        if "code" in wanted:
            signed_in_within(FRESH)
        return 200, self._management.undo(wanted["owner"], wanted["place"], wanted["run"], code=wanted.get("code"), now=now)

    def at_person(self, method, environ, parts, you, now, signed_in_within):
        if method == "GET":
            return 200, self._management.person(parts[0], now=now)
        if method == "PATCH":
            signed_in_within(RECENT)
            self._management.call(parts[0], self._json(environ, "name")["name"], now=now)
            return 204, None
        signed_in_within(FRESH)
        if parts[0] in self._administrators:
            # Otherwise the last one could lock out everybody who can help.
            raise Answer(409, "administrator")
        return 200, self._management.remove_person(parts[0], now=now)

    def at_waiting(self, method, environ, parts, you, now, signed_in_within):
        if method == "DELETE":
            self._management.turn_away(parts[0])
            return 204, None
        signed_in_within(FRESH)
        wanted = self._json(environ, "account", "name")
        # Whoever gets one of these names would manage DAV. Only the tool on the server can do that.
        return 201, self._management.let_in(parts[0], wanted["account"], wanted["name"], reserved=self._administrators, now=now)

    def at_device(self, method, environ, parts, you, now, signed_in_within):
        self._management.withdraw_device(*parts, now=now)
        return 204, None
