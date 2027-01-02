# SPDX-License-Identifier: GPL-3.0-or-later
"""The Radicale storage engine with one more operation: a restore in one step.

The restored collection is built in a folder next to the live one. Unchanged
items are hard links, so only the restored items are written. Then the two
folders are exchanged with one system call. Another device sees the collection
as it was or as it became, never something in between, and a crash leaves one
of the two.

The engine answers 404 for a file that is there but that it cannot read. It
refuses to write over such a file, and so does this.

Only the write fence can ask for this, with a Plan in the WSGI environment; no
HTTP header can put one there. Sign-in and rights are the engine's own.

This uses internals of Radicale 3.9.4 and needs its tests run again for every
other version. It needs Linux and a file system with hard links and exchange.
"""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
import fcntl
from functools import wraps
from http import client
import logging
import os
from pathlib import Path
import pickle
import re
import shutil
from tempfile import TemporaryDirectory

from radicale import httputils, item as radicale_item, pathutils, storage
from radicale.app import Application
from radicale.app.base import Access
from radicale.app.put import prepare

from .access import PolicyRights
from .dav_observation import _scope
from .kept_versions import NotKept
from .shared_with_me import SharedWithMe
from .write_fence import PLAN

_PREFIX = ".Radicale.tmp-restore-"
_AT_FDCWD = -100
# Where the engine and calendar apps keep the color.
_COLOR = {"VCALENDAR": "ICAL:calendar-color", "VADDRESSBOOK": "INF:addressbook-color"}
_TOO_LARGE = ContextVar("dav_too_large", default=False)


class _Limit(int):
    """The largest item, which also remembers that an item of this request was larger.

    The engine answers a larger item like one that somebody else changed. Apps
    then ask the person about two versions, or try again for ever. The engine
    compares "size > limit", and for that Python asks the limit first.
    """

    def __lt__(self, size):
        larger = int(self) < size
        if larger:
            _TOO_LARGE.set(True)
        return larger

    __hash__ = int.__hash__


def _only_when_kept(change):
    """Without its old version in the history a change does not happen."""
    @wraps(change)
    def call(*arguments):
        try:
            return change(*arguments)
        except NotKept as problem:
            logging.getLogger("goreecloud.dav").error("a change was refused, its old version cannot be kept: %s", problem)
            return httputils.INSUFFICIENT_STORAGE
    return call


class DavEngine(Application):
    def __init__(self, configuration):
        super().__init__(configuration)
        self._max_resource_size = _Limit(self._max_resource_size)
        if isinstance(self._rights, PolicyRights):
            self._sharing = SharedWithMe(self._rights, self._rights.collections)

    @_only_when_kept
    def do_PUT(self, environ, base_prefix, path, user, user_groups, request_info):
        _TOO_LARGE.set(False)
        answer = super().do_PUT(environ, base_prefix, path, user, user_groups, request_info)
        if answer is httputils.PRECONDITION_FAILED and _TOO_LARGE.get():
            return httputils.REQUEST_ENTITY_TOO_LARGE
        return answer

    def do_PROPFIND(self, environ, base_prefix, path, user, user_groups, request_info):
        # Somebody who only has calendars of others has no folder yet, and an app would find nothing.
        if user and path == f"/{user}/" and isinstance(self._rights, PolicyRights):
            with self._storage.acquire_lock("r", user):
                there = next(iter(self._storage.discover(path)), None)
            if there is None:
                with self._storage.acquire_lock("w", user):
                    self._storage.create_collection(path)
        return super().do_PROPFIND(environ, base_prefix, path, user, user_groups, request_info)

    def create_collection(self, account, collection, tag, name):
        """For an administrator on this computer. No request leads here."""
        path = _scope(account, collection)
        with self._storage.acquire_lock("w", account, path=path):
            if next(iter(self._storage.discover(path)), None) is not None:
                raise ValueError("collection already exists")
            self._storage.create_collection(f"/{account}/")
            self._storage.create_collection(path, props={"tag": tag, "D:displayname": name})

    def describe(self, places):
        """What each place is called and what color it has, for an administrator. Leaves out what has no folder."""
        found = {}
        with self._storage.acquire_lock("r"):
            for account, collection in places:
                here = self._collection(_scope(account, collection))
                if here is not None:
                    color = here.get_meta(_COLOR[here.tag]) if here.tag in _COLOR else None
                    found[account, collection] = {
                        "title": here.get_meta("D:displayname") or collection,
                        "kind": "contacts" if here.tag == "VADDRESSBOOK" else "calendar",
                        # Some apps add two digits for how much shines through.
                        "color": color[:7].lower() if color and re.fullmatch(r"#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", color) else None}
        return found

    def change_look(self, account, collection, *, title=None, color=None):
        """For an administrator. Apps may not do this in a place of somebody else."""
        path = _scope(account, collection)
        with self._storage.acquire_lock("w", account, path=path):
            here = self._collection(path)
            if here is None:
                raise KeyError("collection unavailable")
            looks = dict(here.get_meta())
            if title is not None:
                looks["D:displayname"] = title
            if color is not None:
                looks[_COLOR[here.tag]] = color
            here.set_meta(looks)

    def _missing(self, user, path, *actions):
        """True when family permissions apply and do not include all of these."""
        if not isinstance(self._rights, PolicyRights):
            return False
        share = self._sharing.sharing_collection_resolver(path, user, set())
        return not set(actions) <= self._rights.actions(user, share["PathMapped"] if share else path)

    @_only_when_kept
    def do_DELETE(self, environ, base_prefix, path, user, user_groups, request_info):
        if self._missing(user, path, "delete"):
            return httputils.NOT_ALLOWED
        return super().do_DELETE(environ, base_prefix, path, user, user_groups, request_info)

    @_only_when_kept
    def do_MOVE(self, environ, base_prefix, path, user, user_groups, request_info):
        # The item disappears from its old place.
        if self._missing(user, path, "delete"):
            return httputils.NOT_ALLOWED
        return super().do_MOVE(environ, base_prefix, path, user, user_groups, request_info)

    @_only_when_kept
    def do_POST(self, environ, base_prefix, path, user, user_groups, request_info):
        plan = environ.get(PLAN)
        if plan is None:
            return super().do_POST(environ, base_prefix, path, user, user_groups, request_info)
        if "w" not in Access(self._rights, user, user_groups, path).permissions:
            return httputils.NOT_ALLOWED
        removes = any(text is None for _, text in plan.steps)
        if self._missing(user, path, "recover", *["delete"] * removes):
            return httputils.NOT_ALLOWED
        with self._storage.acquire_lock("r", user, path=path, request="POST"):
            collection = self._collection(path)
        if collection is None:
            return httputils.CONFLICT
        items = {}
        for name, text in plan.steps:
            items[name] = None if text is None else self._item(path + name, text, collection.tag)
        live = Path(collection._filesystem_path)
        _clear_leftovers(live.parent)
        with TemporaryDirectory(prefix=_PREFIX, dir=live.parent) as folder:
            in_use = os.open(folder, os.O_RDONLY)
            try:
                fcntl.flock(in_use, fcntl.LOCK_EX)
                staged = Path(folder, "staged")
                self._stage(staged, path, items)
                with self._storage.acquire_lock("w", user, path=path, request="POST", actor=user):
                    collection = self._collection(path)
                    if collection is None:
                        return httputils.CONFLICT
                    # Under the lock nothing changes, so read the items once.
                    present = tuple(collection.get_all())
                    collection.get_all = lambda: iter(present)
                    if collection.etag != environ.get("HTTP_IF_MATCH"):
                        return httputils.PRECONDITION_FAILED
                    if not self._fits(collection, items):
                        return httputils.CONFLICT
                    if history := getattr(self._storage, "kept_versions", None):
                        old = {item.href: item for item in present}
                        history.keep([(path, name, old.get(name), "deleted" if item is None else
                                       "changed" if name in old else "new") for name, item in items.items()])
                    self._exchange(live, Path(folder, "collection"), staged, items)
            finally:
                os.close(in_use)
        return client.NO_CONTENT, {}, None, None

    def _collection(self, path):
        found = next(iter(self._storage.discover(path)), None)
        return found if isinstance(found, storage.BaseCollection) and found.tag else None

    def _item(self, path, text, tag):
        """Check one item exactly as the engine does for a single write."""
        prepared, _, _, _, error = prepare(
            radicale_item.read_components(text), path, "", False, True,
            self._max_resource_size, self._max_vevent_rrule_occurrence, tag, False)
        if error:
            raise ValueError("item not accepted")
        item, = prepared
        if item.serialize() != text:
            raise ValueError("item would be stored with other contents")
        return item

    def _cache(self, folder):
        return Path(self._storage._get_collection_cache_subfolder(str(folder), ".Radicale.cache", "item"))

    def _stage(self, staged, path, items):
        """Write the restored items, before the lock that others wait for."""
        staged.mkdir()
        collection = self._storage._collection_class(self._storage, path, filesystem_path=str(staged))
        Path(staged, "items").mkdir()
        Path(staged, "cache").mkdir()
        written = []
        for name, item in items.items():
            if item is None:
                continue
            target = staged / "items" / name
            raw = item.serialize().encode(collection._encoding)
            target.write_bytes(raw)
            if self._storage._use_mtime_and_size_for_item_cache:
                info = target.stat()
                key = collection._item_cache_mtime_and_size(info.st_size, info.st_mtime_ns)
            else:
                key = collection._item_cache_hash(raw)
            cached = staged / "cache" / name
            cached.write_bytes(pickle.dumps((key, *collection._item_cache_content(item))))
            written += target, cached

        def flush(file):
            with file.open("rb") as f:
                self._storage._fsync(f)
        # Together, so that the disk can handle many files in one go.
        with ThreadPoolExecutor(16) as pool:
            for _ in pool.map(flush, written):
                pass

    def _fits(self, collection, items):
        """No UID twice, and no name that is taken by a file nobody can read."""
        uids, readable = set(), set()
        for item in collection.get_all():
            readable.add(item.href)
            if item.href not in items:
                uids.add(item.uid)
        for name, item in items.items():
            if name not in readable and os.path.lexists(os.path.join(collection._filesystem_path, name)):
                return False
            if item is not None:
                if item.uid in uids:
                    return False
                uids.add(item.uid)
        return True

    def _exchange(self, live, new, staged, items):
        cache = self._cache(live)
        inside = cache.is_relative_to(live)

        def leave_out(folder, names):
            return items.keys() & set(names) if Path(folder) in (live, cache) else ()
        # The engine never changes a file in place, so links are safe.
        shutil.copytree(live, new, symlinks=True, copy_function=os.link, ignore=leave_out)
        if inside:
            self._cache(new).mkdir(parents=True, exist_ok=True)
        for name, item in items.items():
            if item is not None:
                os.rename(staged / "items" / name, new / name)
                if inside:
                    os.rename(staged / "cache" / name, self._cache(new) / name)
        for folder, _, _ in os.walk(new):
            self._storage._sync_directory(folder)
        # Radicale's own exchange falls back to three renames, which a crash
        # could interrupt. Here it is one step or none.
        if not pathutils.renameat2 or pathutils.renameat2(
                _AT_FDCWD, os.fsencode(new), _AT_FDCWD, os.fsencode(live), pathutils.RENAME_EXCHANGE):
            raise RuntimeError("folders cannot be exchanged here")
        self._storage._sync_directory(str(live.parent))


def _clear_leftovers(parent):
    """Remove what a killed server left behind. A running one holds the lock."""
    for folder in parent.glob(_PREFIX + "*"):
        try:
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            shutil.rmtree(folder, ignore_errors=True)
        except BlockingIOError:
            pass
        finally:
            os.close(fd)
