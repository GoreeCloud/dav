# SPDX-License-Identifier: GPL-3.0-or-later
"""Show a person the calendars of others that they may read, among their own.

A calendar app looks only into its person's own folder. The engine can show a
collection of somebody else there, under a name of its own: /ben/anna~home/
is /anna/home/. It normally keeps a list of such shares. Here there is none.
What the family permissions say right now is the list, so a new permission
shows up by itself and a withdrawn one is gone with the next request.

This only finds the place. Whether the caller may do something there is
still asked for each request, for the real place and for the caller. The
engine would ask for the owner instead, so it is told that the caller is it.

"~" cannot be in the name of a person or a collection, so such a name is
never one of the person's own collections.
"""
from radicale import httputils

SIGN = "~"


class SharedWithMe:
    """In place of the engine's own BaseSharing, with what the engine uses of it."""

    _enabled = True
    # Nobody shares anything through the engine. The administrator gives permissions.
    permit_create_token = permit_create_map = permit_create_map_for_group = False
    # Names and colors belong to everybody who sees the calendar. Nobody gets a version of their own.
    permit_properties_overlay = enforce_properties_overlay = False

    def __init__(self, rights, collections):
        self._rights, self._collections = rights, collections

    def _share(self, user, account, collection, rest=""):
        path = f"/{account}/{collection}/"
        if account == user or "read" not in self._rights.actions(user, path):
            return None
        return {"ShareType": "map", "PathOrToken": f"/{user}/{account}{SIGN}{collection}/{rest}", "PathMapped": path + rest,
                # The most that a share can give. What is really allowed, the engine asks for the real place.
                # "p": a guest does not rename or recolor what belongs to somebody else.
                "Owner": user, "User": user, "Permissions": "rwp",
                "Conversion": "none", "Properties": None, "Actions": None}

    def sharing_collection_resolver(self, path, user, user_groups):
        """The real place behind a path, or None when it is what it says."""
        parts = path.split("/")
        if not user or len(parts) not in (3, 4) or parts[1] != user:
            return None
        account, sign, collection = parts[2].partition(SIGN)
        return self._share(user, account, collection, *parts[3:]) if sign else None

    def sharing_collection_list(self, User=None, **_):
        """Everything of others that the calling device may read."""
        shares = (self._share(User, *scope) for scope in self._collections()) if User else ()
        return [share for share in shares if share]

    def database_list_sharing(self, **_):
        return []

    def map_create_level(self, permissions):
        return "false"

    def post(self, *_):
        return httputils.METHOD_NOT_ALLOWED
