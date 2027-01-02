# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic-data-only transactional revision journal.

No runtime adapter, production data, network exposure, or production encryption claim.
One private database belongs to one trusted local development operator.
Scope fields are isolation keys, not an authentication mechanism.
"""
from dataclasses import dataclass
from pathlib import Path
from hashlib import sha256
import os
import sqlite3
import stat
from contextlib import closing

from .snapshots import _identifier

MAX_PAYLOAD = 1024 * 1024
# One conflict, or one direct record call.
MAX_BATCH = 64
MAX_BATCH_BYTES = 8 * 1024 * 1024
# One observation of a whole collection.
MAX_ITEMS = 10_000
MAX_COLLECTION_BYTES = 64 * 1024 * 1024
MAX_RECEIPT = 4 * 1024 * 1024
# The whole journal.
MAX_RECORDS = 4096
MAX_REVISIONS = 200_000
MAX_ATTEMPTS = 200_000
MAX_STORED_BYTES = 1024 * 1024 * 1024
_COUNTED = ("revisions", "conflict_receipts", "conflict_decisions", "family_policies",
            "observation_receipts", "restore_attempts", "restore_progress", "device_keys", "identity_links", "kept_versions", "person_names",
            "identity_waiting", "identity_former")

@dataclass(frozen=True)
class Revision:
    resource: str
    revision: str
    payload: bytes

class RecoveryJournal:
    """Append-only fixture history; retrieval never applies a DAV mutation."""

    def __init__(self, path: Path, *, codec=None, max_stored_bytes=MAX_STORED_BYTES):
        if type(max_stored_bytes) is not int or not 1 <= max_stored_bytes <= MAX_STORED_BYTES:
            raise ValueError("invalid fixture storage limit")
        self.max_stored_bytes = max_stored_bytes
        self.codec = codec
        self.path = Path(path)
        parent = self.path.parent
        if (not parent.is_dir() or parent.is_symlink() or parent.stat().st_mode & 0o077
                or parent.stat().st_uid != os.getuid()):
            raise ValueError("private fixture directory required")
        if self.path.exists() or self.path.is_symlink():
            self._check_file()
        else:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        with closing(self._connect()) as db, db:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise ValueError("fixture journal needs local storage")
            db.execute("""CREATE TABLE IF NOT EXISTS revisions (
              account TEXT NOT NULL, collection TEXT NOT NULL,
              resource TEXT NOT NULL, revision TEXT NOT NULL,
              payload BLOB NOT NULL, digest TEXT NOT NULL,
              PRIMARY KEY(account, collection, resource, revision)
            ) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS journal_format (
              singleton INTEGER PRIMARY KEY CHECK(singleton=1),
              format TEXT NOT NULL, key_check BLOB NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS conflict_receipts (
              account TEXT NOT NULL, collection TEXT NOT NULL,
              receipt_id TEXT NOT NULL, payload BLOB NOT NULL, digest TEXT NOT NULL,
              PRIMARY KEY(account, collection, receipt_id)
            ) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS observation_receipts (
              account TEXT NOT NULL, collection TEXT NOT NULL,
              receipt_id TEXT NOT NULL, payload BLOB NOT NULL, digest TEXT NOT NULL,
              PRIMARY KEY(account, collection, receipt_id)
            ) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS conflict_decisions (
              account TEXT NOT NULL, collection TEXT NOT NULL,
              receipt_id TEXT NOT NULL, resource TEXT NOT NULL,
              payload BLOB NOT NULL, digest TEXT NOT NULL,
              PRIMARY KEY(account, collection, receipt_id, resource)
            ) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS restore_attempts (
              account TEXT NOT NULL, collection TEXT NOT NULL,
              attempt_id TEXT NOT NULL,
              stage TEXT NOT NULL CHECK(stage IN ('started','finished')),
              payload BLOB NOT NULL, digest TEXT NOT NULL,
              PRIMARY KEY(account, collection, attempt_id, stage)
            ) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS restore_progress (
              account TEXT NOT NULL, collection TEXT NOT NULL,
              attempt_id TEXT NOT NULL,
              stage TEXT NOT NULL CHECK(stage IN ('admitted','ended')),
              payload BLOB NOT NULL, digest TEXT NOT NULL,
              PRIMARY KEY(account, collection, attempt_id, stage)
            ) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS restore_open (
              account TEXT NOT NULL, collection TEXT NOT NULL,
              attempt_id TEXT NOT NULL,
              PRIMARY KEY(account, collection, attempt_id)
            ) WITHOUT ROWID""")
            # Journals from before restore_open existed.
            db.execute("""INSERT OR IGNORE INTO restore_open
              SELECT account, collection, attempt_id FROM restore_attempts AS s WHERE stage='started'
              AND NOT EXISTS (SELECT 1 FROM restore_attempts AS f WHERE f.account=s.account
              AND f.collection=s.collection AND f.attempt_id=s.attempt_id AND f.stage='finished')""")
            db.execute("""CREATE TABLE IF NOT EXISTS device_keys (
              key_id TEXT PRIMARY KEY, payload BLOB NOT NULL, digest TEXT NOT NULL
            ) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS identity_links (
              person TEXT PRIMARY KEY, payload BLOB NOT NULL
            ) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS person_names (
              person TEXT PRIMARY KEY, payload BLOB NOT NULL
            ) WITHOUT ROWID""")
            # Who signed in without an account here, and who used which account before.
            for table in ("identity_waiting", "identity_former"):
                db.execute(f"CREATE TABLE IF NOT EXISTS {table} (person TEXT PRIMARY KEY, payload BLOB NOT NULL) WITHOUT ROWID")
            # The payload is empty for a new item, and when revisions has it.
            db.execute("""CREATE TABLE IF NOT EXISTS kept_versions (
              number INTEGER PRIMARY KEY AUTOINCREMENT,
              account TEXT NOT NULL, collection TEXT NOT NULL, resource TEXT NOT NULL,
              revision TEXT, at INTEGER NOT NULL,
              what TEXT NOT NULL CHECK(what IN ('new','changed','deleted')),
              payload BLOB NOT NULL
            )""")
            # The number of the device key that made the change. Journals from before December 26, 2026 do not have it.
            if "who" not in {row[1] for row in db.execute("PRAGMA table_info(kept_versions)")}:
                db.execute("ALTER TABLE kept_versions ADD COLUMN who TEXT")
            db.execute("""CREATE INDEX IF NOT EXISTS kept_versions_item
              ON kept_versions(account, collection, resource, revision)""")
            db.execute("CREATE INDEX IF NOT EXISTS kept_versions_at ON kept_versions(at)")
            # From here on the notes are complete: after this one and this time.
            db.execute("""CREATE TABLE IF NOT EXISTS kept_since (
              singleton INTEGER PRIMARY KEY CHECK(singleton=1),
              number INTEGER NOT NULL, at INTEGER NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS family_policies (
              account TEXT NOT NULL, collection TEXT NOT NULL,
              version INTEGER NOT NULL CHECK(version>0),
              payload BLOB NOT NULL, digest TEXT NOT NULL,
              PRIMARY KEY(account, collection, version)
            ) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS family_revocation_reserve (
              account TEXT NOT NULL, collection TEXT NOT NULL,
              reserved_bytes INTEGER NOT NULL CHECK(reserved_bytes>=0),
              reserved_slots INTEGER NOT NULL CHECK(reserved_slots>=0),
              PRIMARY KEY(account, collection)
            ) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS family_pending_revocations (
              account TEXT NOT NULL, collection TEXT NOT NULL,
              payload BLOB NOT NULL, digest TEXT NOT NULL,
              PRIMARY KEY(account, collection)
            ) WITHOUT ROWID""")
            # Rows and bytes per table, kept by the database itself. Adding
            # them up again for every write is slow in a large journal.
            known = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table','trigger')")}
            db.execute("""CREATE TABLE IF NOT EXISTS journal_totals (
              name TEXT PRIMARY KEY, rows INTEGER NOT NULL, bytes INTEGER NOT NULL
            ) WITHOUT ROWID""")
            for table in _COUNTED:
                if f"total_{table}_insert" in known:
                    continue
                db.execute(f"INSERT OR REPLACE INTO journal_totals SELECT '{table}', count(*), "
                           f"coalesce(sum(length(payload)),0) FROM {table}")
                for event, rows, size in (("INSERT", "+1", "+length(NEW.payload)"),
                                          ("DELETE", "-1", "-length(OLD.payload)"),
                                          ("UPDATE", "", "+length(NEW.payload)-length(OLD.payload)")):
                    db.execute(f"CREATE TRIGGER total_{table}_{event.lower()} AFTER {event} ON {table} BEGIN "
                               f"UPDATE journal_totals SET rows=rows{rows}, bytes=bytes{size} WHERE name='{table}'; END")
            fmt = self.codec.format_id if self.codec else "plaintext-fixture-v1"
            marker = db.execute("SELECT format,key_check FROM journal_format WHERE singleton=1").fetchone()
            if marker is None:
                if self.codec and db.execute("SELECT count(*) FROM revisions").fetchone()[0]:
                    raise ValueError("existing journal requires explicit migration")
                check = self.codec.seal(("journal-key-check",), b"fixture-key-check") if self.codec else b""
                db.execute("INSERT INTO journal_format VALUES (1,?,?)", (fmt, check))
            elif marker[0] != fmt:
                raise ValueError("journal format mismatch")
            elif self.codec and self.codec.open(("journal-key-check",), marker[1]) != b"fixture-key-check":
                raise ValueError("journal key verification failed")

    def _check_file(self):
        info = self.path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077
                or info.st_uid != os.getuid() or info.st_nlink != 1):
            raise ValueError("private regular fixture database required")

    def _connect(self, *, flush=True):
        """flush=False is for rows whose loss in a power cut is on the safe side.

        They still reach the disk before any later row that is flushed.
        """
        self._check_file()
        db = sqlite3.connect(self.path, timeout=5)
        # Every operation opens the journal anew. Folding the write-ahead log
        # into the main file each time would cost more than the write itself.
        db.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        db.execute(f"PRAGMA synchronous={'FULL' if flush else 'NORMAL'}")
        return db

    @staticmethod
    def _stored_bytes(db):
        return db.execute("SELECT sum(bytes) FROM journal_totals").fetchone()[0]

    @staticmethod
    def _rows(db, table):
        return db.execute("SELECT rows FROM journal_totals WHERE name=?", (table,)).fetchone()[0]

    @staticmethod
    def _reserved_bytes(db):
        return db.execute("SELECT coalesce(sum(reserved_bytes),0) FROM family_revocation_reserve").fetchone()[0]

    def _check_capacity(self, db, used, stored):
        if used + self._reserved_bytes(db) + len(stored) > self.max_stored_bytes:
            raise ValueError("fixture storage limit reached")
        return used + len(stored)

    def usage(self):
        """Local operator aggregate; no resource identifiers or contents."""
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            return {"stored_payload_bytes": self._stored_bytes(db),
                    "max_stored_payload_bytes": self.max_stored_bytes,
                    "reserved_revocation_bytes": self._reserved_bytes(db),
                    "reserved_revocation_slots": db.execute("SELECT coalesce(sum(reserved_slots),0) FROM family_revocation_reserve").fetchone()[0],
                    "revision_count": db.execute("SELECT count(*) FROM revisions").fetchone()[0],
                    "observation_receipt_count": db.execute("SELECT count(*) FROM observation_receipts").fetchone()[0],
                    "restore_attempt_count": db.execute("SELECT count(*) FROM restore_attempts WHERE stage='started'").fetchone()[0],
                    "receipt_count": db.execute("SELECT count(*) FROM conflict_receipts").fetchone()[0],
                    "decision_count": db.execute("SELECT count(*) FROM conflict_decisions").fetchone()[0]}

    def record(self, account: str, collection: str, revisions):
        self._record(account, collection, revisions)

    def _record(self, account: str, collection: str, revisions, *, receipt=None, observation_receipt=None,
                max_items=MAX_BATCH, max_bytes=MAX_BATCH_BYTES):
        """Internal fixture transaction; persist variants and receipt together."""
        account, collection = _identifier(account), _identifier(collection)
        if receipt is not None:
            receipt_id, receipt_payload = receipt
            if (self.codec is None or not isinstance(receipt_payload, bytes)
                    or len(receipt_payload) > MAX_PAYLOAD
                    or sha256(receipt_payload).hexdigest() != receipt_id):
                raise ValueError("invalid encrypted conflict receipt")
        if observation_receipt is not None:
            if receipt is not None:
                raise ValueError("ambiguous fixture receipt")
            receipt_id, receipt_payload = observation_receipt
            if (self.codec is None or type(receipt_payload) is not bytes
                    or len(receipt_payload) > MAX_RECEIPT
                    or sha256(receipt_payload).hexdigest() != receipt_id):
                raise ValueError("invalid observation receipt")
        items = []
        size = 0
        for r in revisions:
            if len(items) >= max_items or not isinstance(r, Revision):
                raise ValueError("invalid revision batch")
            _identifier(r.resource)
            _identifier(r.revision)
            if not isinstance(r.payload, bytes) or len(r.payload) > MAX_PAYLOAD:
                raise ValueError("invalid revision payload")
            size += len(r.payload)
            if size > max_bytes:
                raise ValueError("revision batch too large")
            items.append(r)
        if not items and observation_receipt is None:
            raise ValueError("empty revision batch")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            used = self._stored_bytes(db)
            count = self._rows(db, "revisions")
            for r in items:
                key = (account, collection, r.resource, r.revision)
                old = db.execute("SELECT payload,digest FROM revisions WHERE account=? AND collection=? AND resource=? AND revision=?", key).fetchone()
                if old is not None:
                    if self._decode(key, *old) != r.payload:
                        raise ValueError("revision identity collision")
                    continue
                if count >= MAX_REVISIONS:
                    raise ValueError("fixture capacity reached")
                stored = self.codec.seal(key, r.payload) if self.codec else r.payload
                used = self._check_capacity(db, used, stored)
                digest = sha256(stored).hexdigest()
                db.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?)", (*key, stored, digest))
                count += 1
            if receipt is not None:
                key = (account, collection, receipt_id)
                aad = ("conflict-receipt", *key)
                old = db.execute("SELECT payload,digest FROM conflict_receipts WHERE account=? AND collection=? AND receipt_id=?", key).fetchone()
                if old is not None:
                    if self._decode(aad, *old) != receipt_payload:
                        raise ValueError("conflict receipt collision")
                else:
                    if db.execute("SELECT count(*) FROM conflict_receipts").fetchone()[0] >= MAX_RECORDS:
                        raise ValueError("fixture receipt capacity reached")
                    stored = self.codec.seal(aad, receipt_payload)
                    self._check_capacity(db, used, stored)
                    db.execute("INSERT INTO conflict_receipts VALUES (?,?,?,?,?)",
                               (*key, stored, sha256(stored).hexdigest()))

            if observation_receipt is not None:
                key = (account, collection, receipt_id)
                aad = ("observation-receipt", *key)
                old = db.execute("SELECT payload,digest FROM observation_receipts WHERE account=? AND collection=? AND receipt_id=?", key).fetchone()
                if old is not None:
                    if self._decode(aad, *old) != receipt_payload:
                        raise ValueError("observation receipt collision")
                else:
                    if db.execute("SELECT count(*) FROM observation_receipts").fetchone()[0] >= MAX_RECORDS:
                        raise ValueError("fixture observation receipt capacity reached")
                    stored = self.codec.seal(aad, receipt_payload)
                    self._check_capacity(db, used, stored)
                    db.execute("INSERT INTO observation_receipts VALUES (?,?,?,?,?)",
                               (*key, stored, sha256(stored).hexdigest()))

    def _observation_receipt_in(self, db, account, collection, receipt_id):
        if self.codec is None:
            raise ValueError("encrypted fixture journal required")
        key = tuple(_identifier(s) for s in (account, collection, receipt_id))
        row = db.execute("SELECT payload,digest FROM observation_receipts WHERE account=? AND collection=? AND receipt_id=?", key).fetchone()
        if row is None:
            raise KeyError("observation receipt unavailable")
        payload = self._decode(("observation-receipt", *key), *row)
        if sha256(payload).hexdigest() != receipt_id:
            raise ValueError("observation receipt identity mismatch")
        return payload

    def recover_receipt(self, account, collection, receipt_id):
        if self.codec is None:
            raise ValueError("encrypted fixture journal required")
        key = tuple(_identifier(s) for s in (account, collection, receipt_id))
        with closing(self._connect()) as db:
            row = db.execute("SELECT payload,digest FROM conflict_receipts WHERE account=? AND collection=? AND receipt_id=?", key).fetchone()
        if row is None:
            raise KeyError("conflict receipt unavailable")
        payload = self._decode(("conflict-receipt", *key), *row)
        if sha256(payload).hexdigest() != receipt_id:
            raise ValueError("conflict receipt identity mismatch")
        return payload

    def _recover_in(self, db, account, collection, resource, revision):
        key = tuple(_identifier(s) for s in (account, collection, resource, revision))
        row = db.execute("SELECT payload,digest FROM revisions WHERE account=? AND collection=? AND resource=? AND revision=?", key).fetchone()
        if row is not None:
            return self._decode(key, *row)
        row = db.execute("SELECT payload,at FROM kept_versions WHERE account=? AND collection=? AND resource=? "
                         "AND revision=? ORDER BY number DESC LIMIT 1", key).fetchone()
        if row is None:
            raise KeyError("revision unavailable")
        return self.codec.open(("kept-version", *key, str(row[1])), row[0])

    def recover(self, account, collection, resource, revision):
        with closing(self._connect()) as db:
            return self._recover_in(db, account, collection, resource, revision)

    def _decode(self, key, stored, digest):
        if sha256(stored).hexdigest() != digest:
            raise ValueError("revision integrity mismatch")
        return self.codec.open(key, stored) if self.codec else stored

    def _record_decision(self, account, collection, receipt_id, resource, payload):
        """Persist one immutable synthetic decision per conflict resource."""
        if self.codec is None or not isinstance(payload, bytes) or len(payload)>MAX_PAYLOAD:
            raise ValueError("invalid encrypted fixture decision")
        key=tuple(_identifier(s) for s in (account, collection, receipt_id, resource))
        aad=("conflict-decision", *key)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM conflict_receipts WHERE account=? AND collection=? AND receipt_id=?", key[:3]).fetchone() is None:
                raise KeyError("conflict receipt unavailable")
            old=db.execute("SELECT payload,digest FROM conflict_decisions WHERE account=? AND collection=? AND receipt_id=? AND resource=?",key).fetchone()
            if old is not None:
                if self._decode(aad,*old)!=payload:
                    raise ValueError("conflict decision already recorded")
                return
            if db.execute("SELECT count(*) FROM conflict_decisions").fetchone()[0]>=MAX_RECORDS:
                raise ValueError("fixture decision capacity reached")
            stored=self.codec.seal(aad,payload)
            self._check_capacity(db, self._stored_bytes(db), stored)
            db.execute("INSERT INTO conflict_decisions VALUES (?,?,?,?,?,?)",(*key,stored,sha256(stored).hexdigest()))

    def recover_decision(self, account, collection, receipt_id, resource):
        if self.codec is None:
            raise ValueError("encrypted fixture journal required")
        key=tuple(_identifier(s) for s in (account, collection, receipt_id, resource))
        with closing(self._connect()) as db:
            row=db.execute("SELECT payload,digest FROM conflict_decisions WHERE account=? AND collection=? AND receipt_id=? AND resource=?",key).fetchone()
        if row is None:
            raise KeyError("conflict decision unavailable")
        return self._decode(("conflict-decision",*key),*row)
