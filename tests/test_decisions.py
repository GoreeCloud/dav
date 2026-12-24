# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.recovery import RecoveryJournal
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.conflicts import preserve_conflicts
from services.dav_policy.decisions import record_decision, load_decision, revalidate_decision

class DecisionTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"fixture.sqlite"
        self.key=AESGCM.generate_key(bit_length=256)
        self.j=RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key))
        def snap(g,r):
            return dict(account="a",collection="c",generation=g,complete=True,resources=r)
        self.doc={"base":snap("g0",{"r":"b"}),"local":snap("g1",{"r":"l"}),"remote":snap("g2",{"r":"r"})}
        self.receipt=preserve_conflicts(self.j,self.doc,{("r","b"):b"base",("r","l"):b"local",("r","r"):b"remote"})
        self.current={k:self.doc[k] for k in ("local","remote")}
    def record(self,choice="local"):
        return record_decision(self.j,"a","c",self.receipt.receipt_id,"r",choice,self.current)
    def load(self,j=None):
        return load_decision(j or self.j,"a","c",self.receipt.receipt_id,"r")
    def test_persistent_choice_and_no_mutation(self):
        d=self.record()
        j=RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key))
        self.assertEqual(self.load(j),d)
        self.assertEqual(d["status"],"recorded_not_applied")
        self.assertEqual(j.recover("a","c","r","r"),b"remote")
        self.assertEqual(revalidate_decision(j,"a","c",self.receipt.receipt_id,"r",self.current),d)
    def test_idempotence(self):
        self.assertEqual(self.record(),self.record())
    def test_conflicting_choice_rejected(self):
        first=self.record()
        with self.assertRaises(ValueError): self.record("remote")
        self.assertEqual(self.load(),first)
    def test_stale_generation(self):
        self.current["local"]["generation"]="g3"
        with self.assertRaises(ValueError): self.record()
        with self.assertRaises(KeyError): self.load()
    def test_stale_revision(self):
        self.current["remote"]["resources"]["r"]="other"
        with self.assertRaises(ValueError): self.record()
    def test_wrong_scope(self):
        self.current["local"]["account"]="other"
        with self.assertRaises(ValueError): self.record()
    def test_stale_after_record(self):
        self.record()
        self.current["remote"]["generation"]="g3"
        with self.assertRaises(ValueError):
            revalidate_decision(self.j,"a","c",self.receipt.receipt_id,"r",self.current)
    def test_invalid_choice(self):
        with self.assertRaises(ValueError): self.record("automatic")
    def test_ciphertext_integrity(self):
        self.record()
        with sqlite3.connect(self.path) as db:
            v=db.execute("SELECT payload FROM conflict_decisions").fetchone()[0]
            v=v[:-1]+bytes([v[-1]^1])
            db.execute("UPDATE conflict_decisions SET payload=?,digest=?",(v,hashlib.sha256(v).hexdigest()))
        with self.assertRaises(ValueError): self.load()
    def test_deleted_choice_rejected(self):
        self.doc["local"]["resources"]={}
        self.receipt=preserve_conflicts(self.j,self.doc,{("r","b"):b"base",("r","r"):b"remote"})
        with self.assertRaises(ValueError): self.record()
        self.assertEqual(self.record("remote")["revision"],"r")
