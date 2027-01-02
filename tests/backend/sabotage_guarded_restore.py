# SPDX-License-Identifier: GPL-3.0-or-later
"""Break one safeguard at a time in a copy and check that a test notices.

Run with the Python environment of the backend tests. Not a unit test itself.
"""
from concurrent.futures import ThreadPoolExecutor
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

product = pathlib.Path(__file__).resolve().parents[2]
MODULE = "services/dav_policy/guarded_restore.py"
ATTEMPTS = "services/dav_policy/restore_attempts.py"
COLLECTION = "services/dav_policy/collection_restore.py"
FENCE = "services/dav_policy/write_fence.py"
ENGINE = "services/dav_policy/engine.py"
ACCESS = "services/dav_policy/access.py"
KEYS = "services/dav_policy/device_keys.py"
TOKENS = "services/dav_policy/identity_tokens.py"
API = "services/dav_policy/device_api.py"
SERVER = "services/dav_policy/server.py"
ADMIN = "services/dav_policy/admin.py"
COPY = "services/dav_policy/snapshot_copy.py"
GATE = "services/dav_policy/policy_gate.py"
KEPT = "services/dav_policy/kept_versions.py"
BACK = "services/dav_policy/going_back.py"
NAMES = "services/dav_policy/dav_observation.py"
SHARED = "services/dav_policy/shared_with_me.py"
WHOSE = "services/dav_policy/whose.py"
JOURNAL = "services/dav_policy/recovery.py"
MANAGE = "services/dav_policy/management.py"
ADMIN_API = "services/dav_policy/admin_api.py"
PAGE = "services/dav_policy/admin_page.py"
SIGN_IN = "services/dav_policy/sign_in.py"
# Where to look first, so that most cases end after a few tests. All of the
# other tests still run when these notice nothing.
FIRST = {MODULE: ["guarded_restore", "attempted_restore", "deleted_restore"],
         ATTEMPTS: ["attempted_restore"], ACCESS: ["device_access"], KEYS: ["device_keys"], GATE: ["device_access"], TOKENS: ["identity_tokens"],
         API: ["device_api"], SERVER: ["server"], ADMIN: ["server", "snapshot_copy"], COPY: ["snapshot_copy"], KEPT: ["kept_versions", "going_back"],
         BACK: ["going_back"], NAMES: ["going_back"], SHARED: ["shared_with_me"], WHOSE: ["whose"], JOURNAL: ["whose"],
         MANAGE: ["admin_api"], ADMIN_API: ["admin_api"], PAGE: ["admin_page"], SIGN_IN: ["admin_page"], COLLECTION: ["collection_restore"], ENGINE: ["collection_restore", "device_access"], FENCE: ["fenced_restore"]}
# These start whole servers. Of the others they come last.
SLOW = {"server", "snapshot_copy", "going_back"}
# Name of what is taken away: (file if not MODULE, code, broken code).
CASES = {
    "no If-Match": ('else {"HTTP_IF_MATCH": before}', "else {}"),
    "no If-None-Match": ('{"HTTP_IF_NONE_MATCH": "*"} if', "{} if"),
    "permission not checked before looking": (
        "    if reason:\n        return _refused(reason)\n    journal", "    journal"),
    "a single write starts without permission": (
        '    if reason:\n        return RestoreResult("refused", reason, False, safety_receipt_id)\n', ""),
    "permission not checked again before the write": (
        "    if not decision.allowed:\n        still_open", "    if False:\n        still_open"),
    "removing needs only the write permission": (
        COLLECTION, '["delete"] * any(', '[] * any('),
    "preview not rechecked": ("already_current = recheck(journal, current)", "already_current = False"),
    "a collection that cannot be kept is ignored": (
        '        return _refused("current_version_not_preserved")', '        safety = "0" * 64'),
    "a replaced version that is not in the history is ignored": (
        '        return RestoreResult("refused", "current_version_not_preserved", False, safety_receipt_id)', "        pass"),
    "the item is not looked at before the write": ("    if found != before:", "    if False:"),
    "answer trusted instead of a read": (
        "    found = _look(request, attempt)\n", '    found = "target"\n'),
    "a run that is only partly there counts as restored": (
        'seen.pop() if len(seen) == 1 else "other"', '"target"'),
    "already current is written anyway": ("    if already_current:", "    if False:"),
    "other file types allowed": (" or resource[-4:] not in _TYPES", ""),
    "a gap in the list counts as deleted": (
        "\n            or _read(request, _scope(account, collection) + resource)[0] != ABSENT):", "):"),
    "no answer counts as deleted": (
        "        except Exception:\n            return None, None\n        return ABSENT, headers",
        "        except Exception:\n            headers = {}\n        return ABSENT, headers"),
    "a restore starts although an earlier one is open": (ATTEMPTS, "            raise UnsettledAttempt()", "            pass"),
    "a restore writes without a note": (
        '        return RestoreResult("refused", "attempt_not_recorded", False, safety_receipt_id)', "        attempt = None"),
    "an unreadable item closes the note": (
        '        return "unconfirmed", "resource_unreadable", True',
        '        return "unconfirmed", "resource_unreadable", not _finish(journal, attempt, "differs")'),
    "anyone can settle an attempt": (
        "    if not decision.allowed:\n        return RestoreResult(\"refused\", decision.reason, attempt_id=attempt.attempt_id, attempt_open=True)\n", ""),
    "a full journal keeps a note open": (ATTEMPTS, '    if stage == "started":\n        journal._check', '    if True:\n        journal._check'),
    "other restores start during a run": (
        ATTEMPTS, " or RUN in (resource, other.resource)", ""),
    "a run writes to a server without a fence": (
        COLLECTION, "    if not write_fence.guards(journal, headers):", "    if False:"),
    "permission not checked again before a run writes": (
        COLLECTION, '    if reason := refusal():\n        return CollectionResult("refused", reason, run',
        '    if False:\n        return CollectionResult("refused", reason, run'),
    "a run brings back an event that was moved": (COLLECTION, "            if _uids(text) & present:", "            if False:"),
    "a run that changed nothing can be undone": (
        COLLECTION, '    if outcome not in ("restored", "differs"):', "    if False:"),
    "a run starts from an old preview": (COLLECTION, "    if rebuilt != preview:", "    if False:"),
    "a run starts without every permission": (COLLECTION, "    for action in needed:", "    for action in ():"),
    "an undo touches items that changed later": (
        COLLECTION, "        elif found != target:", "        elif False:"),
    "a run accepts an unconfirmed deletion": (
        COLLECTION, "            if name not in now and before != ABSENT:", "            if False:"),
    "a restore writes to a server without a fence": (
        "    if not write_fence.guards(journal, headers):", "    if False:"),
    "a note that is dropped on the way goes unnoticed": (
        FENCE, "            return self._app(environ, start_response)\n", "            return self._app(environ, answer)\n"),
    "a note closes while its write is still on the way": (
        "        if restore_attempts.close_unadmitted(journal, attempt):", "        if False:"),
    "a note closes while the server is writing": (
        "    if instance is not None and write_fence.is_alive(journal, instance):", "    if False:"),
    "a server that is gone counts as running": (
        FENCE, "        os.close(fd)\n    return False", "        os.close(fd)\n    return True"),
    "the fence accepts a write after the note is closed": (
        ATTEMPTS, "    db.execute(\"DELETE FROM restore_open WHERE account=? AND collection=? AND attempt_id=?\",\n               (*scope, attempt.attempt_id))", "    pass"),
    "the fence accepts other content": (
        FENCE, "if '\"' + sha256(body).hexdigest() + '\"' != attempt.target_revision:", "if False:"),
    "the fence accepts another item": (FENCE, "if attempt.resource != resource:", "if False:"),
    "the fence accepts a write without its condition": (FENCE, " and conditions == expected", ""),
    "the fence accepts any request for a run": (
        FENCE, """                    if (resource or body or environ["REQUEST_METHOD"] != "POST"
                            or environ.get("HTTP_IF_MATCH") != attempt.before):""", "                    if False:"),
    "a run ignores the rights in the engine": (
        ENGINE, '        if "w" not in Access(self._rights, user, user_groups, path).permissions:', "        if False:"),
    "a run ignores a change in the last moment": (
        ENGINE, 'if collection.etag != environ.get("HTTP_IF_MATCH"):', "if False:"),
    "a run stores the same event twice": (ENGINE, "                if item.uid in uids:", "                if False:"),
    "a run replaces a file that cannot be read": (ENGINE, "            if name not in readable and ", "            if False and "),
    "a run stores something else than asked": (ENGINE, "        if item.serialize() != text:", "        if False:"),
    "a failed exchange goes unnoticed": (ENGINE, '            raise RuntimeError("folders cannot', '            print("folders cannot'),
    "leftovers of a killed server stay": (ENGINE, "            shutil.rmtree(folder, ignore_errors=True)", "            pass"),
    "the folder of a running restore is cleared": (
        ENGINE, "            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n", ""),
    "a device deletes without the permission": (
        ENGINE, """        if self._missing(user, path, "delete"):
            return httputils.NOT_ALLOWED
        return super().do_DELETE""", "        return super().do_DELETE"),
    "a device moves items without the permission to delete": (
        ENGINE, """        # The item disappears from its old place.
        if self._missing(user, path, "delete"):""", "        if False:"),
    "a device restores without the permission": (
        ENGINE, '        if self._missing(user, path, "recover", *["delete"] * removes):', "        if False:"),
    "a guest deletes without the permission": (
        ENGINE, "        share = self._sharing.sharing_collection_resolver(path, user, set())\n",
        "        share = self._sharing.sharing_collection_resolver(path, user, set())\n        if share:\n            return False\n"),
    "somebody with only shared calendars finds nothing": (ENGINE, "            if there is None:\n", "            if False:\n"),
    "a shared calendar shows without the permission": (SHARED, ' or "read" not in self._rights.actions(user, path)', ""),
    "one's own calendar shows twice": (SHARED, "account == user or ", ""),
    "somebody enters through another person's folder": (SHARED, " or parts[1] != user", ""),
    "a guest renames a calendar": (SHARED, '"Permissions": "rwp"', '"Permissions": "rw"'),
    "anybody shares through the engine": (SHARED, "        return httputils.METHOD_NOT_ALLOWED", "        return 200, {}, None, None"),
    "anybody learns whose calendars there are": (WHOSE, "            if not self._may_read(key, account, collection, now):\n                continue\n", ""),
    "anybody learns who changed something": (WHOSE, "        if not self._may_read(key, account, collection, now):\n            return None\n", ""),
    "the devices of others are told": (WHOSE, "device.device if you else None", "device.device"),
    "people see each other's names without a password": (API, "            key = self._device(environ, now)\n            if path == PLACES:", "            key = self._keys.list()[0]\n            if path == PLACES:"),
    "a name is stored for everybody to read": (WHOSE, 'self._journal.codec.seal(("person-name", person), name.strip().encode())', "name.strip().encode()"),
    "nobody notes who changed something": (KEPT, "stored, self.who()))", "stored, None))"),
    "an old journal is not brought up to date": (JOURNAL, 'db.execute("ALTER TABLE kept_versions ADD COLUMN who TEXT")', "pass"),
    "an unclear policy breaks the list": (GATE, "            return self._store.collections()\n        except Exception:", "            return self._store.collections()\n        except KeyError:"),
    "a reading device may write": (ACCESS, '"w" * ("write" in allowed)', '"w" * ("read" in allowed)'),
    "a device sees collections that it may not read": (ACCESS, '"r" * ("read" in allowed)', '"r"'),
    "an app deletes a whole calendar": (ACCESS, '"permit_delete_collection": "False"', '"permit_delete_collection": "True"'),
    "an app replaces a whole calendar": (
        ACCESS, '"permit_overwrite_collection": "False"', '"permit_overwrite_collection": "True"'),
    "a key opens the account of someone else": (KEYS, " and key.actor == actor", ""),
    "a wrong secret is accepted": (KEYS, "if right and key", "if key"),
    "an expired or withdrawn key still works": (KEYS, " and key.usable(now) else None", " else None"),
    "a withdrawn key still works": (KEYS, "self.revoked_at is None and ", ""),
    "a device has more than its key allows": (GATE, "for action in limit if all(", "for action in policy.grants[0].actions if all("),
    "a device has more than its person": (GATE, "            names = [PERSON] + [device]", "            names = [PERSON][:0] + [device]"),
    "a device keeps what was withdrawn from it": (GATE, "            names = [PERSON] + [device] * any(", "            names = [PERSON] + [device] * 0 * any("),
    "a half-done withdrawal of a permission is ignored": (
        GATE, """            policy = self._store.current(account, collection, require_clear=True)
            names""", """            policy = self._store.current(account, collection)
            names"""),
    "a withdrawn sign-in still works": (TOKENS, '        if live.get("active") is not True:', "        if False:"),
    "the online answer may be about another sign-in": (TOKENS, "        if any(live.get(name) != claims[name] for", "        if any(False for"),
    "the online answer may lack the permission": (TOKENS, '        if scope not in str(live.get("scope", "")).split(" "):', "        if False:"),
    "a sign-in for another service works": (
        TOKENS, "        if audience != self._audience and audience != [self._audience]:", "        if False:"),
    "a token of a stranger causes requests": (TOKENS, '        if early.get("iss") != self._issuer:', "        if False:"),
    "an expired sign-in works": (
        TOKENS, "        if now >= expires + TOLERANCE or now - issued > MAX_LIFETIME + TOLERANCE:", "        if False:"),
    "an unknown app works": (TOKENS, '        if claims["client_id"] not in self._clients:', "        if False:"),
    "tokens may go to another address": (TOKENS, '(at.scheme, at.netloc) != ("https", self._at.netloc)', "False"),
    "weak keys are accepted": (TOKENS, " and key.key_size >= 2048", ""),
    "certificates need not be checked": (
        TOKENS, "        if self._context.verify_mode != ssl.CERT_REQUIRED or not self._context.check_hostname:", "        if False:"),
    "a sign-in alone opens an account": (API, "        if actor is None:", "        if False:"),
    "a person sees the devices of everyone": (API, "for key in self._keys.list() if key.actor == actor]", "for key in self._keys.list()]"),
    "an old sign-in makes a new password": (API, "        if not 0 <= now - person.signed_in_at <= FRESH:", "        if False:"),
    "anyone withdraws a device": (API, "        if key is None:\n            raise Answer(401, \"invalid_password\"", "        if key is None and not self._keys.list():\n            raise Answer(401, \"invalid_password\""),
    "a device only seems withdrawn": (API, "            self._keys.revoke(key.key_id, now=now)\n", ""),
    "apps are sent to any address": (SERVER, "public is not None and not _plain_address(public)", "False"),
    "two people share an account": (API, "if person in rows or actor in (", "if person in rows or actor in () and ("),
    "the server listens to the network": (
        SERVER, 'if not ipaddress.ip_address(host.strip("[]")).is_loopback or not', "if not"),
    "two servers use one data folder": (SERVER, "        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)\n", "        pass\n"),
    "others can read the key file": (SERVER, " or info.st_mode & 0o077 or", " or"),
    "a setting with a typing mistake is ignored": (
        SERVER, '            raise BadSettings(f"unknown setting: {where}{name}")', "            pass"),
    "an item cannot be moved behind HTTPS": (SERVER, '        environ["SERVER_PORT"] = "443"\n', ""),
    "a profile asks for no encryption": (SERVER, '        environ["HTTP_X_FORWARDED_PROTO"] = "https"\n', ""),
    "a client chooses the address in answers": (SERVER, '        environ.pop("HTTP_X_SCRIPT_NAME", None)\n', ""),
    "names of people are in the log": (
        SERVER, 'record.getMessage() if ours else f"{record.module}, line {record.lineno}"', "record.getMessage()"),
    "an item too large for the history is accepted": (
        SERVER, '{"server": {"max_resource_size": str(MAX_PAYLOAD)}}', '{"server": {"max_resource_size": "9000000"}}'),
    "a changed item is not kept": (KEPT, '                history.keep([(self.path, href, old, "new" if old is None else "changed")])', "                pass"),
    "a deleted item is not kept": (KEPT, '                history.keep([(self.path, href, old, "deleted")])', "                pass"),
    "an item is kept only after the change": (
        KEPT, """                history.keep([(self.path, href, old, "deleted")])
            super().delete(href)
""", """                super().delete(href)
                history.keep([(self.path, href, old, "deleted")])
"""),
    "a moved item is not kept": (KEPT, 'history.keep([(item.collection.path, item.href, item, "deleted"),\n', "history.keep([\n"),
    "an item that a move replaces is not kept": (KEPT, 'to_href, target, "new" if', 'to_href, None, "new" if'),
    "a change happens although nothing was kept": (KEPT, "            raise NotKept(type(problem).__name__) from None", "            pass"),
    "old versions never end": (KEPT, "(now - self._days * DAY,)", "(-1,)"),
    "recent versions make room": (KEPT, "(now - RECENT,)", "(now + DAY,)"),
    "the history grows without a limit": (KEPT, "if (rows < MAX_ROWS and used + size <= MAX_BYTES", "if (True"),
    "a whole collection can go without a trace": (KEPT, """            if href is None:
                raise NotKept("whole collections are not deleted")
""", ""),
    "a restore leaves no trace of what it replaces": (ENGINE, 'if history := getattr(self._storage, "kept_versions", None):', "if history := None:"),
    "a full history ends as a server error": (ENGINE, "        except NotKept as problem:", "        except ZeroDivisionError as problem:"),
    "too large looks like changed by somebody else": (ENGINE, "        if answer is httputils.PRECONDITION_FAILED and _TOO_LARGE.get():", "        if False:"),
    "a conflict after a too large item looks too large": (ENGINE, "        _TOO_LARGE.set(False)\n", ""),
    "going back needs no code": (BACK, "        if code != right:", "        if False:"),
    "looking at a preview writes": (BACK, "        right = sha256(repr(preview)", "        prepare()\n        right = sha256(repr(preview)"),
    "a restore that did not end is overlooked": (
        BACK, "for attempt in restore_attempts.open_attempts(self._site.journal, **scope):", "for attempt in ():"),
    "a gap in the history is overlooked": (
        KEPT, 'if number <= db.execute("SELECT number FROM kept_since").fetchone()[0]:', "if False:"),
    "a time before the history counts": (KEPT, 'if at < db.execute("SELECT at FROM kept_since").fetchone()[0]:', "if False:"),
    "a later change decides about the past": (
        KEPT, "return {name: version for _, name, version in rows}", "return {name: version for _, name, version in rows[::-1]}"),
    "names with accents arrive garbled": (SERVER, '.encode("latin-1").decode("utf-8")', ""),
    "an item name leads to another folder": (NAMES, 'return "/" not in name and', "return"),
    "a copy of the data carries its key": (ADMIN, "    if data.resolve() in key.resolve().parents:", "    if False:"),
    "preparing replaces a key": (ADMIN, "os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW", "os.O_CREAT | os.O_NOFOLLOW"),
    "a copy does not wait for a change": (COPY, '        with site.engine._storage.acquire_lock("r"):', "        if True:"),
    "a changed file in a copy goes unnoticed": (
        COPY, "    if any(_checksum(path) != wanted[name] for name, path in files.items()):", "    if False:"),
    "a missing file in a copy goes unnoticed": (COPY, "    if files.keys() != wanted.keys():", "    if False:"),
    "a copy may hold links to other places": (COPY, "if path.is_symlink() or not", "if not"),
    "a copy opens with any key": (
        COPY, '            raise BadCopy("the history does not open with this key") from None', "            pass"),
    "restoring a copy mixes with what is there": (
        COPY, '    if any(data.iterdir()):\n        raise ValueError("the data folder is not empty")\n', ""),
    "a removed person keeps the devices": (ADMIN, "            site.keys.revoke(key_id, now=now)", "            pass"),
    "everybody who signs in is an administrator": (ADMIN_API, " or you not in self._administrators:", ":"),
    "any app may manage DAV": (ADMIN_API, "person.client_id != APP or ", ""),
    "a permission for devices is enough to manage DAV": (ADMIN_API, 'SCOPE = "dav.server.manage"', 'SCOPE = "dav.devices.manage"'),
    "an old sign-in changes something": (ADMIN_API, "            if not 0 <= now - person.signed_in_at <= seconds:", "            if False:"),
    "a sign-in from the future counts": (ADMIN_API, "if not 0 <= now - person.signed_in_at <= seconds:", "if now - person.signed_in_at > seconds:"),
    "an administrator can be taken out": (ADMIN_API, "        if parts[0] in self._administrators:", "        if False:"),
    "administrators without the app are accepted": (SERVER, '        if administrators and APP not in identity["apps"]:', "        if False:"),
    "a phone gets the blame for going back": (ADMIN_API, "        nobody()\n", ""),
    "a change on an old view of the table counts": (
        MANAGE, "        if policy.revision != revision:", "        if (revision := policy.revision) is None:"),
    "an owner can be shut out of the own place": (MANAGE, "        if person == owner:", "        if False:"),
    "access without an end": (MANAGE, "        if type(until) is not int or not now < until <= now + MAX_DAYS * DAY:", "        if type(until) is not int:"),
    "somebody who may only look can change": (MANAGE, '{"look": READ,', '{"look": FULL,'),
    "a person taken out keeps the devices": (
        MANAGE, "        for key_id in devices:\n            self._site.keys.revoke(key_id, now=now)", "        for key_id in devices:\n            pass"),
    "a person taken out can still sign in": (MANAGE, "        self._site.people.unlink_actor(person)", "        pass"),
    "a person who comes back finds the old access": (MANAGE, "                self._withdraw_all(owner, name, person)", "                pass"),
    "a stranger gets the account of somebody else": (MANAGE, "        if back is None and account in {a.lower() for a in self._accounts()}:", "        if False:"),
    "capital letters make an account look free": (MANAGE, "{a.lower() for a in self._accounts()}", "self._accounts()"),
    "the account of a person who left is free": (MANAGE, " | self._site.people.former() | ", " | "),
    "an account with access but without a calendar is free": (MANAGE, "{owner} | {g.actor for g in self._site.policies.current(owner, name).grants if not g.revoked}", "{owner}"),
    "an account with only a device is free": (MANAGE, " | {k.actor for k in self._site.keys.list()}\n", "\n"),
    "somebody let in becomes an administrator": (MANAGE, "        if account in reserved:", "        if False:"),
    "who comes back gets another account": (MANAGE, "        if back is not None and account != back:", "        if False:"),
    "letting in works with an old sign-in": (ADMIN_API, '        signed_in_within(FRESH)\n        wanted = self._json(environ, "account", "name")', '        wanted = self._json(environ, "account", "name")'),
    "the link itself takes any account": (API, '                raise ValueError("already linked")\n            if any(account', '                pass\n            if any(account'),
    "the link itself forgets who left": (API, '                raise ValueError("account of somebody else")', "                pass"),
    "anybody can be linked without waiting": (API, '                raise KeyError("nobody waits")\n            if any(', "                pass\n            if any("),
    "the door has no limit": (API, "            if known is None and len(waits) >= MAX_WAITING:", "            if False:"),
    "who waited long ago stays": (API, "if now - wait[\"last\"] >= WAITING]:", "if False]:"),
    "a changed username goes unnoticed": (API, '"called_before": None if w["first_name"] == w["name"] else w["first_name"]', '"called_before": None'),
    "people are noted although nobody can let them in": (API, "            if self._doorbell:", "            if True:"),
    "a renamed person counts twice": (WHOSE, '"INSERT INTO person_names VALUES (?,?) ON CONFLICT(person) DO UPDATE SET payload=excluded.payload"', '"INSERT OR REPLACE INTO person_names VALUES (?,?)"'),
    "the device of somebody else is withdrawn": (MANAGE, "k.key_id == key_id and k.actor == person for", "k.key_id == key_id for"),
    "a time that has not come yet": (MANAGE, "not 0 <= at <= now or", "not 0 <= at or"),
    "the page shows titles of what stays": (MANAGE, '"stays": len(found["stays"])', '"stays": found["stays"]'),
    "the time line shows more than it says": (
        MANAGE, '{"at": c["at"], "what": c["what"]}', "c"),
    "a name turns the text around": (MANAGE, "        return len(validate_identifier(text)) <= MAX_NAME", "        return 0 < len(text) <= MAX_NAME"),
    "the sign-in answer may be for somebody else's browser": (PAGE, 'secrets.compare_digest(given.get("state", "").encode(), begun.state.encode())', "True"),
    "a sign-in answer works twice": (PAGE, "begun, until = self._starts.pop(", "begun, until = self._starts.get("),
    "a sign-in may wait for days": (PAGE, "begun is None or now >= until or", "begun is None or"),
    "the answer may come from another Identity": (PAGE, 'given.get("iss", self._verifier.issuer) != self._verifier.issuer', "False"),
    "anybody opens the pages": (PAGE, " or actor not in self._administrators:", ":"),
    "a sign-in of somebody else is left open": (PAGE, "                self._sign_in.end(tokens.refresh, now)", "                pass"),
    "the two tokens may be of two people": (PAGE, "person.subject != tokens.subject or ", ""),
    "another site can change something": (PAGE, "        if environ.get(\"HTTP_X_DAV_ADMIN\") != \"1\" or not self._own_page(", "        if False and not self._own_page("),
    "another site can read": (PAGE, "environ.get(\"HTTP_X_DAV_ADMIN\") != \"1\" or ", ""),
    "another site can sign somebody out": (PAGE, "            if not self._own_page(environ):", "            if False:"),
    "a sign-in never ends by itself": (PAGE, "            if now - session.used >= IDLE or now - session.began >= LONGEST:", "            if now - session.began >= LONGEST:"),
    "a sign-in in use never ends": (PAGE, "now - session.used >= IDLE or now - session.began >= LONGEST:", "now - session.used >= IDLE:"),
    "signing out forgets only the cookie": (PAGE, "            session = self._sessions.pop(_name(word), None)", "            session = self._sessions.get(_name(word))"),
    "signing out leaves the sign-in at Identity": (PAGE, "session.refresh and not self._sign_in.end(session.refresh, now)", "False"),
    "a sign-in that Identity ended goes on": (PAGE, '        if seen[0].startswith("401") and', "        if False and"),
    "scripts can read the cookie": (PAGE, "Path=/; Secure; HttpOnly; SameSite=Lax", "Path=/; Secure; SameSite=Lax"),
    "a page runs any script": (PAGE, "script-src 'self';", "script-src 'self' 'unsafe-inline';"),
    "an old page gets files of the new one": (PAGE, " and version == self._files.version and", " and"),
    "the sign-in answer may be an old one": (SIGN_IN, '        if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), begun.nonce.encode()):', "        if False:"),
    "the sign-in answer may be for another app": (SIGN_IN, "        if audience not in (self._client, [self._client]) or", "        if"),
    "an old sign-in counts as fresh": (SIGN_IN, "        if begun.fresh and signed_in < now - 300:", "        if False:"),
    "a stolen code is of use": (SIGN_IN, '"code_verifier": begun.verifier}', '"code_verifier": ""}'),
    "an ID token stands in for an access token": (TOKENS, '        if header.get("typ") != kind:', "        if False:"),
    "pages without an address of their own": (SERVER, "or public is None or not administrators):", "or not administrators):"),
    "the fence does not say when the engine is done": (
        FENCE, "            restore_attempts.mark_ended(self._journal, attempt)", "            pass"),
}

def main():
    changes, lost = {}, []
    for name, (*module, old, new) in CASES.items():
        module = module[0] if module else MODULE
        source = (product / module).read_text()
        if source.count(old) != 1:
            lost.append(name)
        changes[name] = module, source.replace(old, new)
    if lost:
        # The code moved. Update CASES; never drop a case to get past this.
        raise SystemExit(f"cannot place: {lost}")

    def check(change):
        module, broken = change
        with tempfile.TemporaryDirectory() as folder:
            copy = pathlib.Path(folder) / "product"
            shutil.copytree(product, copy, ignore=shutil.ignore_patterns(".git", "docs", "__pycache__"))
            (copy / module).write_text(broken)
            files = [copy / "tests" / f"test_{name}.py" for name in ("device_keys", "identity_tokens")]
            files += [copy / "tests/backend" / f"test_{name}.py" for name in ("device_access", "shared_with_me", "whose", "device_api", "admin_api", "admin_page", "going_back", "kept_versions", "server", "snapshot_copy")]
            files += sorted((copy / "tests/backend").glob("test_*_restore.py"))
            names = {file: file.stem.removeprefix("test_") for file in files}
            files.sort(key=lambda file: (names[file] not in FIRST.get(module, ()), names[file] in SLOW))
            run = subprocess.run([sys.executable, "-B", "-m", "unittest", "-f", *(str(f.relative_to(copy)) for f in files)],
                                 cwd=copy, capture_output=True, text=True)
        # Only failed tests count. The engine logs lines that start alike.
        return re.findall(r"^(?:FAIL|ERROR): (test_\w+) \(", run.stderr, re.M)

    # Without a change nothing may fail, or the check would prove nothing.
    if failed := check((MODULE, (product / MODULE).read_text())):
        raise SystemExit(f"already failing: {failed}")
    missed = 0
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for name, noticed in zip(changes, pool.map(check, changes.values())):
            missed += not noticed
            print("noticed" if noticed else "MISSED", "-", name, noticed, flush=True)
    print("missed:", missed)
    return bool(missed)


if __name__ == "__main__":
    sys.exit(main())
