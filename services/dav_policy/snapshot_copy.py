# SPDX-License-Identifier: GPL-3.0-or-later
"""A complete copy of a DAV server, made while it runs, and the way back.

The calendars and the history must fit together. So changes wait for a moment
while the history is copied and the calendars are linked into a folder next
to them. The engine never changes a file in place, so the links then stay as
they are and can be copied without anyone waiting.

The copy holds calendars and contacts in the clear. Give it to a backup
program that encrypts, such as Kopia, and delete it. It does not hold the key
of the history, on purpose: keep that key apart, or the history is lost.
"""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import tempfile

from .encrypted_recovery import FixturePayloadCodec
from .recovery import RecoveryJournal

VERSION = 1
_LINKS = ".copying-"


class BadCopy(ValueError):
    pass


def _leave_out(folder, names):
    # Half-written files, and a cache that the engine builds again. What the
    # phones need to go on from where they are stays in.
    cache = Path(folder).name == ".Radicale.cache"
    return [n for n in names if n.startswith(".Radicale.tmp-") or n == ".Radicale.lock" or cache and n == "item"]


def _files(folder):
    """Every file with its path. Anything else than files and folders is refused."""
    found = {}
    for parent, folders, files in os.walk(folder):
        for name in (*folders, *files):
            path = Path(parent, name)
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise BadCopy("the copy holds something that is not a file")
        found |= {str(Path(parent, name).relative_to(folder)): Path(parent, name) for name in files}
    return found


def _checksum(path):
    with open(path, "rb") as file:
        digest = sha256()
        while block := file.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _flush(folder):
    for parent, _, files in os.walk(folder):
        for path in (*(os.path.join(parent, name) for name in files), parent):
            fd = os.open(path, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


def make(site, target, *, now):
    """Write a new folder. It has its name only when it is complete."""
    target = Path(target).absolute()
    if target.exists() or target.is_symlink():
        raise ValueError("the folder for the copy already exists")
    if site.data.resolve() in target.parent.resolve().parents or site.data.resolve() == target.parent.resolve():
        raise ValueError("the copy must be outside the data folder")
    for left in site.data.glob(_LINKS + "*"):
        shutil.rmtree(left)
    links = site.data / (_LINKS + secrets.token_hex(4))
    work = Path(tempfile.mkdtemp(prefix=target.name + ".", suffix=".unfinished", dir=target.parent))
    try:
        with site.engine._storage.acquire_lock("r"):
            shutil.copytree(site.data / "store", links, copy_function=os.link, symlinks=True, ignore=_leave_out)
            with closing(sqlite3.connect(site.journal.path)) as source, \
                    closing(sqlite3.connect(work / "journal.sqlite")) as copy:
                source.backup(copy)
                # One file, without a write-ahead log next to it.
                copy.execute("PRAGMA journal_mode=DELETE")
        shutil.copytree(links, work / "store", symlinks=True)
        files = {name: _checksum(path) for name, path in sorted(_files(work).items())}
        (work / "manifest.json").write_text(json.dumps({"version": VERSION, "made_at": now, "files": files}, indent=1))
        for path in work.rglob("*"):
            path.chmod(0o700 if path.is_dir() else 0o600)
        _flush(work)
        os.rename(work, target)
        _flush_name(target)
    finally:
        shutil.rmtree(links, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    return {"files": len(files), "made_at": now}


def _flush_name(path):
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def check(folder, key):
    """Everything is there, unchanged, and opens with this key."""
    folder = Path(folder)
    files = _files(folder)
    try:
        manifest = json.loads(files.pop("manifest.json").read_text())
        wanted, made_at = manifest["files"], manifest["made_at"]
        if manifest["version"] != VERSION or type(wanted) is not dict or "journal.sqlite" not in wanted:
            raise BadCopy("unknown kind of copy")
    except (KeyError, TypeError, OSError, json.JSONDecodeError):
        raise BadCopy("the copy has no usable list of its files") from None
    if files.keys() != wanted.keys():
        raise BadCopy("files are missing or were added")
    if any(_checksum(path) != wanted[name] for name, path in files.items()):
        raise BadCopy("a file was changed")
    with tempfile.TemporaryDirectory() as temp:
        # Opening it may write, so never open the copy itself.
        shutil.copyfile(files["journal.sqlite"], Path(temp, "journal.sqlite"))
        Path(temp, "journal.sqlite").chmod(0o600)
        try:
            journal = RecoveryJournal(Path(temp, "journal.sqlite"), codec=FixturePayloadCodec(key))
            with closing(journal._connect()) as db:
                if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise BadCopy("the history is damaged")
        except (ValueError, sqlite3.DatabaseError):
            raise BadCopy("the history does not open with this key") from None
    return {"files": len(files), "made_at": made_at}


def restore(folder, data, key):
    """Fill an empty data folder. Never replaces anything."""
    folder, data = Path(folder), Path(data)
    found = check(folder, key)
    data.mkdir(mode=0o700, exist_ok=True)
    if any(data.iterdir()):
        raise ValueError("the data folder is not empty")
    (data / "history").mkdir(mode=0o700)
    shutil.copyfile(folder / "journal.sqlite", data / "history" / "journal.sqlite")
    (data / "history" / "journal.sqlite").chmod(0o600)
    shutil.copytree(folder / "store", data / "store")
    _flush(data)
    return found
