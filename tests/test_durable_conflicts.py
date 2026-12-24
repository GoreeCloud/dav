# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.recovery import RecoveryJournal, Revision
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.conflicts import preserve_conflicts, load_conflict_receipt

class DurableConflictTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"fixture.sqlite"
        self.key=AESGCM.generate_key(bit_length=256)
        self.journal=RecoveryJournal(self.path, codec=FixturePayloadCodec(self.key))
        def snap(g, resources):
            return dict(account="a",collection="c",generation=g,complete=True,resources=resources)
        self.doc={"base":snap("base",{"r":"old"}),"local":snap("local",{}),
                  "remote":snap("remote",{"r":"new"})}
        self.payloads={("r","old"):b"old fixture",("r","new"):b"new fixture"}
    def test_reopen_receipt_with_deletion(self):
        r=preserve_conflicts(self.journal,self.doc,self.payloads)
        reopened=RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key))
        data=load_conflict_receipt(reopened,"a","c",r.receipt_id)
        self.assertEqual(data["generations"],["base","local","remote"])
        self.assertIsNone(data["conflicts"][0]["local"])
        self.assertEqual(data["conflicts"][0]["remote"],"new")
        self.assertEqual(reopened.recover("a","c","r","old"),b"old fixture")
    def test_repeated_receipt_idempotent(self):
        first=preserve_conflicts(self.journal,self.doc,self.payloads)
        second=preserve_conflicts(self.journal,self.doc,self.payloads)
        self.assertEqual(first.receipt_id,second.receipt_id)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM conflict_receipts").fetchone()[0],1)
    def test_wrong_scope(self):
        r=preserve_conflicts(self.journal,self.doc,self.payloads)
        with self.assertRaises(KeyError):
            load_conflict_receipt(self.journal,"other","c",r.receipt_id)
    def test_receipt_corruption(self):
        r=preserve_conflicts(self.journal,self.doc,self.payloads)
        with sqlite3.connect(self.path) as db:
            v=db.execute("SELECT payload FROM conflict_receipts").fetchone()[0]
            v=v[:-1]+bytes([v[-1]^1])
            db.execute("UPDATE conflict_receipts SET payload=?,digest=?",(v,hashlib.sha256(v).hexdigest()))
        with self.assertRaises(ValueError):
            load_conflict_receipt(self.journal,"a","c",r.receipt_id)
    def test_conflict_receipt_and_revisions_atomic(self):
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TRIGGER fixture_failure BEFORE INSERT ON conflict_receipts BEGIN SELECT RAISE(ABORT,'fixture failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            preserve_conflicts(self.journal,self.doc,self.payloads)
        for rev in ("old","new"):
            with self.assertRaises(KeyError): self.journal.recover("a","c","r",rev)
    def test_no_conflict_no_receipt(self):
        self.doc["remote"]["resources"]={"r":"old"}
        r=preserve_conflicts(self.journal,self.doc,{})
        self.assertIsNone(r.receipt_id)
    def test_collision_no_receipt(self):
        self.journal.record("a","c",[Revision("r","new",b"different")])
        with self.assertRaises(ValueError): preserve_conflicts(self.journal,self.doc,self.payloads)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM conflict_receipts").fetchone()[0],0)
    def test_receipt_is_ciphertext(self):
        preserve_conflicts(self.journal,self.doc,self.payloads)
        with sqlite3.connect(self.path) as db:
            stored=db.execute("SELECT payload FROM conflict_receipts").fetchone()[0]
        self.assertNotIn(b'"generations"',stored)
        self.assertNotIn(b'"conflicts"',stored)
