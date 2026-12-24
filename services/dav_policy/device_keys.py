# SPDX-License-Identifier: GPL-3.0-or-later
"""One password per person and device, made by DAV and shown once.

Calendar and contacts apps can only send a name and a password. They must
never get the password of a person's account, so each device gets a random
one of its own. It can be withdrawn without touching the other devices.

The password has 256 random bits. That is why one SHA-256 is enough to store
it: it cannot be guessed, unlike a password that a person chose. The stored
row is encrypted as well and bound to its key ID.

This says who is calling and sets the most that the device may do: only read,
or everything. The family permissions of its person decide the rest, for
every request. Who may create a key is decided in device_api.
"""
from contextlib import closing
from dataclasses import dataclass, replace
from hashlib import sha256
import hmac
import json
import re
import secrets

from .encrypted_recovery import FixturePayloadCodec
from .recovery import RecoveryJournal

MAX_KEYS = 4096
READ = frozenset({"read"})
FULL = frozenset({"read", "write", "delete", "recover"})
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_PASSWORD = re.compile(r"dav-([0-9a-f]{16})-([A-Za-z0-9_-]{43})")


@dataclass(frozen=True)
class DeviceKey:
    key_id: str
    actor: str
    device: str
    actions: tuple[str, ...]
    created_at: int
    expires_at: int
    revoked_at: int | None = None

    def usable(self, now):
        return self.revoked_at is None and now < self.expires_at


class DeviceKeys:
    def __init__(self, journal):
        if not isinstance(journal, RecoveryJournal) or not isinstance(journal.codec, FixturePayloadCodec):
            raise ValueError("encrypted fixture journal required")
        self._journal = journal

    def issue(self, *, actor, device, actions, now, expires_at):
        """Return the new key and its password. The password is not stored."""
        for name in (actor, device):
            if type(name) is not str or not _NAME.fullmatch(name):
                raise ValueError("invalid name")
        if type(now) is not int or type(expires_at) is not int or not 0 <= now < expires_at:
            raise ValueError("invalid time")
        if type(actions) is not frozenset or actions not in (READ, FULL):
            raise ValueError("invalid actions")
        key = DeviceKey(secrets.token_hex(8), actor, device, tuple(sorted(actions)), now, expires_at)
        secret = secrets.token_urlsafe(32)
        with closing(self._journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self._journal._rows(db, "device_keys") >= MAX_KEYS:
                raise ValueError("too many device keys")
            if any((k.actor, k.device) == (actor, device) and k.usable(now) for k, _ in self._all(db)):
                raise ValueError("this device already has a key")
            stored = self._seal(key, sha256(secret.encode()).hexdigest())
            self._journal._check_capacity(db, self._journal._stored_bytes(db), stored)
            db.execute("INSERT INTO device_keys VALUES (?,?,?)", (key.key_id, stored, sha256(stored).hexdigest()))
        return key, f"dav-{key.key_id}-{secret}"

    def verify(self, actor, password, *, now):
        """Return the key when it is right and usable now, otherwise None."""
        match = _PASSWORD.fullmatch(password) if type(password) is str else None
        if match is None:
            return None
        with closing(self._journal._connect()) as db:
            row = db.execute("SELECT key_id,payload,digest FROM device_keys WHERE key_id=?", (match[1],)).fetchone()
        if row is None:
            return None
        key, checksum = self._open(row)
        right = hmac.compare_digest(checksum, sha256(match[2].encode()).hexdigest())
        return key if right and key.actor == actor and key.usable(now) else None

    def revoke(self, key_id, *, now):
        """Works at the next request, also when the storage is full."""
        with closing(self._journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT key_id,payload,digest FROM device_keys WHERE key_id=?", (key_id,)).fetchone()
            if row is None:
                raise KeyError("device key unavailable")
            key, checksum = self._open(row)
            if key.revoked_at is None:
                key = replace(key, revoked_at=now)
                stored = self._seal(key, checksum)
                db.execute("UPDATE device_keys SET payload=?, digest=? WHERE key_id=?",
                           (stored, sha256(stored).hexdigest(), key_id))
        return key

    def list(self):
        with closing(self._journal._connect()) as db:
            return tuple(key for key, _ in self._all(db))

    def _all(self, db):
        return [self._open(row) for row in db.execute("SELECT key_id,payload,digest FROM device_keys ORDER BY key_id")]

    def _seal(self, key, checksum):
        raw = json.dumps([key.actor, key.device, key.actions, key.created_at, key.expires_at, key.revoked_at, checksum],
                         separators=(",", ":")).encode("ascii")
        return self._journal.codec.seal(("device-key", key.key_id), raw)

    def _open(self, row):
        key_id, stored, digest = row
        actor, device, actions, *times, checksum = json.loads(
            self._journal._decode(("device-key", key_id), stored, digest))
        return DeviceKey(key_id, actor, device, tuple(actions), *times), checksum
