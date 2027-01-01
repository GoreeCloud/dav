# SPDX-License-Identifier: GPL-3.0-or-later
"""What DAV Admin can show and change. No HTTP and no sign-in in here; admin_api has both.

It uses the same parts as the administrator's tool on the server, and gives
less: it cannot make device passwords, prepare a server, copy and restore the
data, or link anyone who did not sign in and wait. Contents of calendars stay
out of every answer, with one exception: a preview of going back names the
entries that would change, because nobody could decide without them.
"""
import re
import secrets
from threading import Lock

from .device_keys import FULL, READ
from .going_back import GoingBack
from .identifiers import validate_identifier
from .privacy import PERSON, Grant
from .whose import MAX_NAME

DAY = 86400
MAX_DAYS = 3660
MAX_HISTORY_DAYS = 31
MAX_PLACES = 200
_MAY = {"look": READ, "change": FULL}
_COLOR = re.compile(r"#[0-9a-f]{6}")
# It becomes part of addresses. Without capital letters no two look the same.
_ACCOUNT = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
# What everybody who is new gets.
_FIRST = (("calendar", "Home", "#3566b8"), ("contacts", "People", "#2f7d4f"))
_KINDS = {"calendar": "VCALENDAR", "contacts": "VADDRESSBOOK"}


class Refused(Exception):
    """word is fixed text for a program, never something that a person wrote."""

    def __init__(self, status, word):
        super().__init__(word)
        self.status, self.word = status, word


class Management:
    def __init__(self, site):
        self._site, self._back = site, Lock()

    # What is there

    def overview(self, *, now):
        """The table of DAV Admin: every place, everybody who uses DAV, and who may do what."""
        places = [(owner, name) for owner, name in self._site.policies.collections()]
        looks = self._site.engine.describe(places)
        return {"kept_days": self._site.history.days, "people": self._people(now, {owner for owner, _ in places}), "waiting": self._site.people.waiting(now=now),
                "places": [self._place(owner, name, looks[owner, name], now) for owner, name in places if (owner, name) in looks]}

    def person(self, person, *, now):
        """One person with their devices. The passwords are not known to anyone."""
        self._known(person, now)
        devices = [{"id": k.key_id, "name": k.device, "access": "full" if set(k.actions) == FULL else "read",
                    "created_at": k.created_at, "expires_at": k.expires_at}
                   for k in sorted(self._site.keys.list(), key=lambda k: (k.device, k.key_id)) if k.actor == person and k.usable(now)]
        return {"id": person, "name": self._site.names.of(person), "devices": devices}

    def history(self, owner, name, *, days, now):
        """When something changed and how, for the time line. Not what it was."""
        self._exists(owner, name)
        if type(days) is not int or not 1 <= days <= MAX_HISTORY_DAYS:
            raise Refused(400, "invalid_request")
        since = max(now - days * DAY, self._site.history.since())
        return {"since": since, "changes": [{"at": c["at"], "what": c["what"]}
                                            for c in reversed(self._site.history.list(owner, name, limit=5000)) if c["at"] >= since]}

    # What the administrator changes

    def allow(self, owner, name, person, may, *, revision, until, now):
        """may is "nothing", "look" or "change". The next request of every device follows it."""
        policy = self._exists(owner, name)
        if type(may) is not str or may != "nothing" and may not in _MAY:
            raise Refused(400, "invalid_request")
        if person == owner:
            raise Refused(409, "owner")
        if policy.revision != revision:
            raise Refused(409, "changed_meanwhile")
        try:
            return {"revision": self._allow(policy, person, may, until, now).revision}
        except ValueError:
            # Somebody else was faster by a moment, such as the tool on the server.
            if self._exists(owner, name).revision != revision:
                raise Refused(409, "changed_meanwhile") from None
            raise

    def _allow(self, policy, person, may, until, now):
        place = policy.account, policy.collection, policy.revision
        if may == "nothing":
            if any(g.actor == person and g.device == PERSON and not g.revoked for g in policy.grants):
                return self._site.policies.revoke_grant(*place, person, PERSON)
            return policy
        self._known(person, now)
        if type(until) is not int or not now < until <= now + MAX_DAYS * DAY:
            raise Refused(400, "invalid_request")
        return self._site.policies.set_grant(*place, Grant(person, PERSON, _MAY[may], until))

    def add_place(self, owner, kind, title, color, *, now):
        self._known(owner, now)
        if type(kind) is not str or kind not in _KINDS or not _named(title) or not _colored(color):
            raise Refused(400, "invalid_request")
        if len(self._site.policies.collections()) >= MAX_PLACES:
            raise Refused(409, "too_many_places")
        # People may call two places the same, so the address does not come from the title.
        name = f"{kind}-{secrets.token_hex(5)}"
        self._site.engine.create_collection(owner, name, _KINDS[kind], title.strip())
        self._site.engine.change_look(owner, name, color=color)
        policy = self._site.policies.create(owner, name)
        self._site.policies.set_grant(owner, name, policy.revision, Grant(owner, PERSON, FULL, now + MAX_DAYS * DAY))
        return {"owner": owner, "place": name}

    def change_place(self, owner, name, *, title=None, color=None):
        self._exists(owner, name)
        if title is None and color is None or title is not None and not _named(title) or color is not None and not _colored(color):
            raise Refused(400, "invalid_request")
        self._site.engine.change_look(owner, name, title=None if title is None else title.strip(), color=color)

    def call(self, person, name, *, now):
        self._known(person, now)
        if not _named(name):
            raise Refused(400, "invalid_request")
        self._site.names.call(person, name)

    def let_in(self, waiting, account, name, *, reserved=frozenset(), now):
        """Somebody who signed in and waits gets an account in DAV, with a calendar and an address book.

        Nobody ever gets an account that belongs or belonged to somebody else:
        everything in it would come along. reserved are names that stand for more
        than an account.
        """
        found = next((w for w in self._site.people.waiting(now=now) if w["id"] == waiting), None)
        if found is None:
            raise Refused(404, "not_found")
        back = found["account"]
        if not _named(name) or type(account) is not str or account != back and not _ACCOUNT.fullmatch(account):
            raise Refused(400, "invalid_request")
        if account in reserved:
            raise Refused(409, "administrator")
        if back is not None and account != back:
            raise Refused(409, "has_an_account")
        if back is None and account in {a.lower() for a in self._accounts()}:
            raise Refused(409, "account_in_use")
        places = self._site.policies.collections()
        new = not any(owner == account for owner, _ in places)
        if new and len(places) + len(_FIRST) > MAX_PLACES:
            raise Refused(409, "too_many_places")
        try:
            self._site.people.let_in(waiting, account)
        except KeyError:
            raise Refused(404, "not_found") from None
        except ValueError:
            # Somebody else was faster by a moment.
            raise Refused(409, "account_in_use") from None
        # If one of the next steps fails, the person is in with less, never with more.
        self._site.names.call(account, name)
        if new:
            for kind, title, color in _FIRST:
                self.add_place(account, kind, title, color, now=now)
        return {"person": account, "new": new}

    def turn_away(self, waiting):
        try:
            self._site.people.turn_away(waiting)
        except KeyError:
            raise Refused(404, "not_found") from None

    def _accounts(self):
        """Every account that means something already, also of people who are out of DAV."""
        found = set(self._site.people.actors()) | self._site.people.former() | {k.actor for k in self._site.keys.list()}
        for owner, name in self._site.policies.collections():
            found |= {owner} | {g.actor for g in self._site.policies.current(owner, name).grants if not g.revoked}
        return found

    def withdraw_device(self, person, key_id, *, now):
        if not any(k.key_id == key_id and k.actor == person for k in self._site.keys.list()):
            raise Refused(404, "not_found")
        self._site.keys.revoke(key_id, now=now)

    def remove_person(self, person, *, now):
        """Everything stops at once. What this person owns stays, and others keep their access to it."""
        self._known(person, now)
        # First the devices, because they work without Identity.
        devices = [k.key_id for k in self._site.keys.list() if k.actor == person and k.usable(now)]
        for key_id in devices:
            self._site.keys.revoke(key_id, now=now)
        self._site.people.unlink_actor(person)
        self.withdraw_everywhere(person)
        return {"withdrawn_devices": len(devices)}

    def withdraw_everywhere(self, person):
        """Whoever comes back later starts without access to the places of others."""
        for owner, name in self._site.policies.collections():
            if owner != person:
                self._withdraw_all(owner, name, person)

    def _withdraw_all(self, owner, name, person, tries=5):
        try:
            policy = self._site.policies.current(owner, name)
            for grant in policy.grants:
                if grant.actor == person and not grant.revoked:
                    policy = self._site.policies.revoke_grant(owner, name, policy.revision, person, grant.device)
        except ValueError:
            # Changed in between. Look again; what is withdrawn already stays so.
            if tries == 1:
                raise
            self._withdraw_all(owner, name, person, tries - 1)

    # Going back

    def go_back(self, owner, name, at, *, code=None, now):
        """Without a code only what would happen. Only that code does it, and only while nothing changed."""
        self._exists(owner, name)
        if type(at) is not int or not 0 <= at <= now or code is not None and type(code) is not str:
            raise Refused(400, "invalid_request")
        try:
            before = self._site.history.first_after(owner, name, at)
        except ValueError:
            raise Refused(409, "too_long_ago") from None
        if before is None:
            return {"would": [], "stays": 0, "code": None}
        return self._going(lambda back: back.go(owner, name, before, code=code), owner, name, code, now)

    def undo(self, owner, name, run, *, code=None, now):
        self._exists(owner, name)
        if type(run) is not str or not re.fullmatch(r"[0-9a-f-]{8,64}", run) or code is not None and type(code) is not str:
            raise Refused(400, "invalid_request")
        return self._going(lambda back: back.undo(owner, name, run, code=code), owner, name, code, now)

    def _going(self, step, owner, name, code, now):
        if not self._back.acquire(timeout=20):
            raise Refused(503, "busy")
        try:
            with GoingBack(self._site, now=now) as back:
                found = step(back)
        except (ValueError, KeyError):
            # Somebody changed something since the preview, or an earlier step has not ended.
            raise Refused(409, "look_again") from None
        finally:
            self._back.release()
        if code is not None and "restored" in found:
            return {"done": found["restored"], "undo": found["undo"]}
        who = {k.key_id: k.actor for k in self._site.keys.list()}
        would = []
        for step_ in found["would"]:
            last = next(iter(self._site.history.list(owner, name, item=step_["item"], limit=1)), None)
            person = who.get(last["who"]) if last else None
            would.append({"action": step_["action"], "title": step_["title"], "then": step_["then"], "now": step_["now"],
                          "changed_at": last and last["at"], "what": last and last["what"],
                          "by": self._site.names.of(person) if person else None})
        return {"would": would, "stays": len(found["stays"]), "code": found["code"]}

    # Shared by several

    def _people(self, now, owners):
        keys = [k for k in self._site.keys.list() if k.usable(now)]
        inside = set(self._site.people.actors()) | {k.actor for k in keys}
        return [{"id": person, "name": self._site.names.of(person), "uses_dav": person in inside,
                 "devices": sum(k.actor == person for k in keys),
                 "next_end": min((k.expires_at for k in keys if k.actor == person), default=None)}
                for person in sorted(inside | owners)]

    def _known(self, person, now):
        if type(person) is not str or person not in {p["id"] for p in self._people(now, {o for o, _ in self._site.policies.collections()})}:
            raise Refused(404, "not_found")

    def _exists(self, owner, name):
        try:
            return self._site.policies.current(owner, name)
        except (KeyError, ValueError):
            raise Refused(404, "not_found") from None

    def _place(self, owner, name, look, now):
        policy = self._site.policies.current(owner, name)
        access = {}
        for grant in policy.grants:
            if grant.device == PERSON and grant.actor != owner and not grant.revoked and now < grant.expires_at:
                access[grant.actor] = {"may": "change" if "write" in grant.actions else "look", "until": grant.expires_at}
        return {"owner": owner, "place": name, "revision": policy.revision, "access": access} | look


def _named(text):
    """One line, not too long, without characters that turn the text around."""
    try:
        return len(validate_identifier(text)) <= MAX_NAME
    except ValueError:
        return False


def _colored(text):
    return type(text) is str and _COLOR.fullmatch(text) is not None
