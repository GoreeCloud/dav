# SPDX-License-Identifier: GPL-3.0-or-later
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.recovery import RecoveryJournal, Revision, MAX_BATCH
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.conflicts import preserve_conflicts

def snap(g, r):
    return dict(account="a", collection="c", generation=g, complete=True, resources=r)

class ConflictTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"fixture.sqlite"
        self.key=AESGCM.generate_key(bit_length=256)
        self.journal=RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key))
        self.doc={"base":snap("b",{"r":"b"}),"local":snap("l",{"r":"l"}),"remote":snap("r",{"r":"r"})}
        self.payloads={("r","b"):b"base fixture",("r","l"):b"local fixture",("r","r"):b"remote fixture"}
    def test_three_variants_reopen(self):
        receipt=preserve_conflicts(self.journal,self.doc,self.payloads)
        self.assertTrue(receipt.preview.blocked)
        self.assertEqual(receipt.preserved_count,3)
        self.assertEqual(receipt.generations,("b","l","r"))
        self.assertEqual(receipt.conflicts[0].local,"l")
        reopened=RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key))
        for (resource,revision),payload in self.payloads.items():
            self.assertEqual(reopened.recover("a","c",resource,revision),payload)
            self.assertNotIn(payload,self.path.read_bytes())
    def test_delete_edit(self):
        self.doc["local"]["resources"]={}
        self.payloads.pop(("r","l"))
        receipt=preserve_conflicts(self.journal,self.doc,self.payloads)
        self.assertIsNone(receipt.conflicts[0].local)
        self.assertEqual(receipt.preserved_count,2)
    def test_both_create(self):
        self.doc["base"]["resources"]={}
        self.payloads.pop(("r","b"))
        receipt=preserve_conflicts(self.journal,self.doc,self.payloads)
        self.assertIsNone(receipt.conflicts[0].base)
        self.assertEqual(receipt.preserved_count,2)
    def test_missing_payload_no_partial_write(self):
        self.payloads.pop(("r","r"))
        with self.assertRaises(ValueError): preserve_conflicts(self.journal,self.doc,self.payloads)
        with self.assertRaises(KeyError): self.journal.recover("a","c","r","b")
    def test_extra_payload_rejected(self):
        self.payloads[("other","v")]=b"unnecessary"
        with self.assertRaises(ValueError): preserve_conflicts(self.journal,self.doc,self.payloads)
    def test_collision_rolls_back(self):
        self.journal.record("a","c",[Revision("r","r",b"other payload")])
        with self.assertRaises(ValueError): preserve_conflicts(self.journal,self.doc,self.payloads)
        with self.assertRaises(KeyError): self.journal.recover("a","c","r","b")
        self.assertEqual(self.journal.recover("a","c","r","r"),b"other payload")
    def test_scope_mismatch(self):
        self.doc["remote"]["account"]="b"
        with self.assertRaises(ValueError): preserve_conflicts(self.journal,self.doc,self.payloads)
    def test_incomplete(self):
        self.doc["remote"]["complete"]=False
        with self.assertRaises(ValueError): preserve_conflicts(self.journal,self.doc,self.payloads)
    def test_no_conflict(self):
        self.doc["remote"]["resources"]={"r":"b"}
        receipt=preserve_conflicts(self.journal,self.doc,{})
        self.assertEqual(receipt.preserved_count,0)
        self.assertFalse(receipt.preview.blocked)
    def test_plaintext_rejected(self):
        plain=RecoveryJournal(self.path.parent/"plain.sqlite")
        with self.assertRaises(ValueError): preserve_conflicts(plain,self.doc,self.payloads)
    def test_batch_bound(self):
        keys=[str(i) for i in range(MAX_BATCH)]
        doc={"base":snap("b",{k:"b" for k in keys}),"local":snap("l",{k:"l" for k in keys}),"remote":snap("r",{k:"r" for k in keys})}
        with self.assertRaises(ValueError): preserve_conflicts(self.journal,doc,{})
    def test_guardian_priority_preserved(self):
        for snapshot in self.doc.values(): snapshot["resources"]["d"]="prior"
        self.doc["local"]["resources"].pop("d")
        receipt=preserve_conflicts(self.journal,self.doc,self.payloads)
        self.assertEqual(receipt.preview.reason,"deletion_limit")
        self.assertEqual(receipt.preserved_count,3)
