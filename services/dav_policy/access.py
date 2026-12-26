# SPDX-License-Identifier: GPL-3.0-or-later
"""Sign-in with a device key, and the family permissions for every request.

Radicale asks one plugin who is calling and another what that caller may do.
These two plugins answer from the device keys and the family permissions.
Nothing is remembered between requests, so a withdrawn key or permission
counts from the next request on. Without a clear answer the answer is no.

Reading and writing items follows the permissions "read" and "write". The
engine knows no separate right to delete an item, so DavEngine checks
"delete" itself. Collections cannot be created, replaced or deleted by an
app; that is work for an administrator.
"""
from contextvars import ContextVar
import logging
import time

from radicale import config
from radicale.auth import BaseAuth
from radicale.rights import BaseRights

from .kept_versions import storage_with

# The sign-in and the permission check of a request run in the same thread.
# Every request that gets past the sign-in has set this itself.
_CALLER = ContextVar("dav_caller", default=None)


def nobody():
    """What this thread does next is no device's doing. It may have served a phone just before."""
    _CALLER.set(None)


def _now():
    return int(time.time())


class KeyAuth(BaseAuth):
    def __init__(self, configuration, keys, clock):
        super().__init__(configuration)
        # The engine puts this in its log and searches in it. With the plugin
        # itself here, a wrong password would end as a server error.
        self._type = "device key"
        self._keys, self._clock = keys, clock

    def _login(self, login, password):
        _CALLER.set(None)
        key = self._keys.verify(login, password, now=self._clock())
        if key is None:
            # Without the name: people type passwords into the wrong field.
            logging.getLogger("goreecloud.dav").warning("a sign-in was refused")
            return ""
        _CALLER.set((key.actor, key.device, key.actions, key.key_id))
        return key.actor


class PolicyRights(BaseRights):
    def __init__(self, configuration, gate, clock):
        super().__init__(configuration)
        self._gate, self._clock = gate, clock

    def actions(self, user, path):
        """What the calling device may do in the collection of this path."""
        caller, parts = _CALLER.get(), path.strip("/").split("/")
        if not user or caller is None or caller[0] != user or len(parts) < 2:
            return frozenset()
        return self._gate.allowed(account=parts[0], collection=parts[1], actor=user,
                                  device=caller[1], limit=caller[2], now=self._clock())

    def collections(self):
        return self._gate.collections()

    def authorization(self, user, user_groups, path):
        caller, path = _CALLER.get(), path.strip("/")
        if not user or caller is None or caller[0] != user:
            return ""
        if path in ("", user):
            # Needed to find one's own collections. The engine then asks for
            # each of them and lists only those that the device may read.
            return "R"
        if path.count("/") != 1:
            return ""
        allowed = self.actions(user, path)
        return "r" * ("read" in allowed) + "w" * ("write" in allowed)


def configuration(folder, keys, gate, history, *, clock=_now):
    """Settings for DavEngine with everything closed that DAV does not need."""
    history.who = lambda: caller[3] if (caller := _CALLER.get()) else None
    settings = config.load([])
    settings.update({
        "auth": {"type": lambda c: KeyAuth(c, keys, clock)},
        "rights": {"type": lambda c: PolicyRights(c, gate, clock),
                   "permit_delete_collection": "False", "permit_overwrite_collection": "False"},
        "storage": {"type": storage_with(history), "filesystem_folder": str(folder), "filesystem_fsync": "True"},
        "web": {"type": "none"}}, "GoreeCloud DAV", privileged=True)
    return settings
