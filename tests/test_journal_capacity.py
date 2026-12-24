# SPDX-License-Identifier: GPL-3.0-or-later
import os
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.recovery import RecoveryJournal, Revision, MAX_STORED_BYTES
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.conflicts import preserve_conflicts
from services.dav_policy.decisions import record_decision

class JournalCapacityTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"fixture.sqlite"
        self.codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256))
    def journal(self, limit):
        return RecoveryJournal(self.path,codec=self.codec,max_stored_bytes=limit)
    def test_encryption_overhead_counted(self):
        j=self.journal(29)
        j.record("a","c",[Revision("r","v",b"x")])
        self.assertEqual(j.usage()["stored_payload_bytes"],29)
        with self.assertRaises(ValueError): j.record("a","c",[Revision("r","v2",b"")])
    def test_batch_rolls_back_on_capacity(self):
        j=self.journal(50)
        with self.assertRaises(ValueError):
            j.record("a","c",[Revision("r","v",b"x"),Revision("r","w",b"y")])
        self.assertEqual(j.usage()["revision_count"],0)
    def test_idempotent_at_capacity(self):
        j=self.journal(29)
        r=Revision("r","v",b"x")
        j.record("a","c",[r]); j.record("a","c",[r])
        self.assertEqual(j.usage()["stored_payload_bytes"],29)
    def test_reopen_lower_limit_preserves_reads(self):
        j=self.journal(100)
        j.record("a","c",[Revision("r","v",b"payload")])
        j=self.journal(1)
        self.assertEqual(j.recover("a","c","r","v"),b"payload")
        with self.assertRaises(ValueError): j.record("a","c",[Revision("r","w",b"x")])
    def test_receipt_capacity_is_atomic(self):
        j=self.journal(60)
        def snap(g,r): return dict(account="a",collection="c",generation=g,complete=True,resources=r)
        doc={"base":snap("b",{}),"local":snap("l",{"r":"l"}),"remote":snap("r",{"r":"r"})}
        with self.assertRaises(ValueError): preserve_conflicts(j,doc,{("r","l"):b"x",("r","r"):b"y"})
        self.assertEqual(j.usage()["revision_count"],0)
        self.assertEqual(j.usage()["receipt_count"],0)
    def test_decision_capacity_is_atomic(self):
        j=self.journal(10000)
        def snap(g,r): return dict(account="a",collection="c",generation=g,complete=True,resources=r)
        doc={"base":snap("b",{}),"local":snap("l",{"r":"l"}),"remote":snap("r",{"r":"r"})}
        receipt=preserve_conflicts(j,doc,{("r","l"):b"x",("r","r"):b"y"})
        used=j.usage()["stored_payload_bytes"]
        j=self.journal(used)
        with self.assertRaises(ValueError):
            record_decision(j,"a","c",receipt.receipt_id,"r","local",{"local":doc["local"],"remote":doc["remote"]})
        self.assertEqual(j.usage()["decision_count"],0)
        self.assertEqual(j.usage()["stored_payload_bytes"],used)
    def test_hardlink_rejected(self):
        j=self.journal(100)
        os.link(self.path,self.path.parent/"alias.sqlite")
        with self.assertRaises(ValueError): j.usage()
    def test_invalid_limit(self):
        for limit in (0,-1,True,MAX_STORED_BYTES+1):
            with self.assertRaises(ValueError): self.journal(limit)
