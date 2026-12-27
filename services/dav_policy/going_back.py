# SPDX-License-Identifier: GPL-3.0-or-later
"""Take a calendar or address book, or one item in it, back to an earlier moment.

For the administrator, next to a running server. The notes of KeptVersions say
what the collection held at that moment. The restore itself is the one of
collection_restore: a preview first, then one step for all of it or nothing,
through a write fence, and with an undo. Items that were added later stay.

A preview has a short code. Only that code does what the preview showed, and
only while the collection is still the same.

Whoever can run this has the key and the data anyway. So it does not ask the
family permissions. Over the network only an administrator who is signed in
reaches it, through management.py.
"""
from datetime import datetime, timezone
from hashlib import sha256
import io
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from radicale.rights import BaseRights

from . import restore_attempts
from .access import configuration
from .collection_restore import apply_collection, preview_collection_undo, preview_towards
from .dav_observation import Observation, capture_observed
from .engine import DavEngine
from .guarded_restore import settle_attempt
from .observation_history import _receipt, _validate, record_observation
from .policy_gate import FixturePolicyGate
from .privacy import Decision
from .recovery import MAX_PAYLOAD, Revision
from .write_fence import WriteFence

WHO = dict(policy_revision="administrator", actor="administrator", device="administrator")


class _Gate(FixturePolicyGate):
    def authorize(self, **_):
        return Decision(True, "administrator")


class _Rights(BaseRights):
    def authorization(self, user, user_groups, path):
        return "rw" if path.strip("/").count("/") == 1 else "R"


class GoingBack:
    """Use it with "with": it closes its write fence at the end."""

    def __init__(self, site, *, now):
        self._site, self._now = site, now
        self._gate = _Gate(site.policies)
        settings = configuration(site.data / "store", site.keys, self._gate, site.history)
        settings.update({"auth": {"type": "none"}, "rights": {"type": _Rights},
                         "server": {"max_resource_size": str(MAX_PAYLOAD)}}, "administrator", privileged=True)
        self._fence = WriteFence(DavEngine(settings), site.journal)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._fence.close()

    def _request(self, method, path, body="", *, expected, mime="application/xml", **headers):
        raw, answer = body.encode(), {}
        environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "SCRIPT_NAME": "", "QUERY_STRING": "",
                   "CONTENT_LENGTH": str(len(raw)), "CONTENT_TYPE": mime, "wsgi.input": io.BytesIO(raw),
                   "wsgi.errors": io.StringIO(), "wsgi.url_scheme": "https", "SERVER_NAME": "localhost",
                   "SERVER_PORT": "443", "SERVER_PROTOCOL": "HTTP/1.1", "HTTP_HOST": "localhost", "HTTP_DEPTH": "0"} | headers
        text = b"".join(self._fence(environ, lambda status, pairs, _=None: answer.update(
            code=int(status.split()[0]), headers=dict(pairs)))).decode()
        if answer["code"] != expected:
            raise ValueError("unexpected answer")
        return answer["headers"], text

    def _look(self, scope):
        """What is there now, after settling what a crash may have left open."""
        for attempt in restore_attempts.open_attempts(self._site.journal, **scope):
            if settle_attempt(self._gate, self._request, attempt, now=self._now, **WHO).attempt_open:
                raise ValueError("an earlier restore has not ended; try again in a minute")
        return capture_observed(self._request, journal=self._site.journal, **scope)

    def _then(self, current, scope, before, item):
        """The collection as it was, as an observation that a restore can use."""
        old = self._site.history.state_before(**scope, number=before)
        if item is not None:
            if item not in old:
                raise ValueError("this item did not change since then")
            old = {item: old[item]}
        now = {r.resource: r for r in current.revisions}
        rows = [r for name, r in now.items() if name not in old or old[name] == r.revision]
        rows += [Revision(name, version, self._site.journal.recover(*scope.values(), name, version))
                 for name, version in old.items() if version is not None and (name not in now or now[name].revision != version)]
        rows = tuple(sorted(rows, key=lambda r: r.resource))
        text = "\n".join(f"{r.revision} {r.resource}" for r in rows)
        return Observation(**scope, generation='"' + sha256(text.encode()).hexdigest() + '"', revisions=rows)

    def go(self, account, collection, before, *, item=None, code=None):
        """Without a code nothing is written, not even into the history."""
        scope = dict(account=account, collection=collection)
        current = self._look(scope)
        then = self._then(current, scope, before, item)
        receipt_id = sha256(_receipt(then, _validate(self._site.journal, then, **scope))).hexdigest()
        preview = preview_towards(self._site.journal, self._request, current,
                                  {r.resource: r.revision for r in then.revisions}, receipt_id)
        return self._answer(preview, current, code, lambda: record_observation(self._site.journal, then, **scope))

    def undo(self, account, collection, run_id, *, code=None):
        scope = dict(account=account, collection=collection)
        current = self._look(scope)
        preview = preview_collection_undo(self._site.journal, self._request, current, run_id=run_id, **scope)
        return self._answer(preview, current, code, lambda: None)

    def _answer(self, preview, current, code, prepare):
        right = sha256(repr(preview).encode()).hexdigest()[:12]
        if code is None or not preview.steps:
            now = {r.resource: r.payload.decode() for r in current.revisions}

            def title_of(step):
                # What is there afterwards, or what goes away.
                return title(now[step.resource] if step.action == "remove" else self._site.journal.recover(
                    preview.account, preview.collection, step.resource, step.target).decode())

            def seen(text):
                return None if text is None else facts(text)

            def then(step):
                return None if step.action == "remove" else seen(self._site.journal.recover(
                    preview.account, preview.collection, step.resource, step.target).decode())
            return {"would": [{"item": s.resource, "action": s.action, "title": title_of(s), "then": then(s), "now": seen(now.get(s.resource))}
                              for s in preview.steps],
                    "stays": [{"item": name, "why": why} for name, why in preview.kept],
                    "unchanged": len(preview.unchanged), "code": right if preview.steps else None}
        if code != right:
            raise ValueError("this is not the code of what would happen now; look at a new preview")
        prepare()
        result = apply_collection(self._gate, self._request, preview, now=self._now, **WHO)
        if result.status != "restored":
            raise ValueError(f"{result.status}: {result.reason}")
        return {"restored": len(preview.steps), "undo": result.run_id}


def facts(text):
    """What helps a person to see the difference: the name, and when it is. "start" is UTC when the zone is known."""
    inside, start = False, None
    for line in text.replace("\r\n ", "").replace("\r\n\t", "").split("\r\n"):
        head, _, value = line.partition(":")
        name, *settings = head.upper().split(";")
        if name == "BEGIN":
            # A time zone has times of its own, and so may an alarm.
            inside = value.upper() in ("VEVENT", "VTODO")
        elif inside and start is None and name in ("DTSTART", "DUE"):
            zone = next((s.partition("=")[2].strip('"') for s in head.split(";")[1:] if s.upper().startswith("TZID=")), None)
            start = _moment(value, zone)
    return {"title": title(text), "start": start}


def _moment(value, zone):
    try:
        if len(value) == 8:
            return datetime.strptime(value, "%Y%m%d").date().isoformat()
        when = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
        if value.endswith("Z"):
            return when.isoformat() + "Z"
        if zone is not None:
            return when.replace(tzinfo=ZoneInfo(zone)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return when.isoformat()
    except (ValueError, ZoneInfoNotFoundError):
        # Something odd is left out, never guessed.
        return None


def title(text):
    """The name of an event, task or contact, for people to recognize it."""
    for line in text.replace("\r\n ", "").replace("\r\n\t", "").split("\r\n"):
        name, _, value = line.partition(":")
        if name.partition(";")[0].upper() in ("SUMMARY", "FN"):
            return value.replace("\\,", ",").replace("\\;", ";")
    return None
