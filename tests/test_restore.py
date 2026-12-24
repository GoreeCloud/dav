# SPDX-License-Identifier: GPL-3.0-or-later
import dataclasses
import tempfile
import unittest
from pathlib import Path
from services.dav_policy.recovery import RecoveryJournal, Revision
from services.dav_policy.restore import plan_restore, verify_restore

class RestoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.journal = RecoveryJournal(Path(temp.name)/"synthetic.sqlite")
        self.journal.record("a","c",[Revision("r","old",b"original"),Revision("r","new",b"changed")])
        self.doc = dict(account="a",collection="c",generation="g1",
                        complete=True,resources={"r":"new"})
    def test_restore_preview_roundtrip(self):
        plan = plan_restore(self.journal,self.doc,"r","old")
        self.assertEqual(plan.expected_current,"new")
        self.assertEqual(verify_restore(self.journal,plan,self.doc),b"original")
        self.assertEqual(self.journal.recover("a","c","r","new"),b"changed")
    def test_deleted_resource_preview(self):
        self.doc["resources"]={}
        plan=plan_restore(self.journal,self.doc,"r","old")
        self.assertIsNone(plan.expected_current)
        self.assertEqual(verify_restore(self.journal,plan,self.doc),b"original")
    def test_changed_revision_rejected(self):
        plan=plan_restore(self.journal,self.doc,"r","old")
        self.doc["resources"]["r"]="newer"
        with self.assertRaises(ValueError): verify_restore(self.journal,plan,self.doc)
    def test_changed_generation_rejected(self):
        plan=plan_restore(self.journal,self.doc,"r","old")
        self.doc["generation"]="g2"
        with self.assertRaises(ValueError): verify_restore(self.journal,plan,self.doc)
    def test_incomplete_snapshot_rejected(self):
        self.doc["complete"]=False
        with self.assertRaises(ValueError): plan_restore(self.journal,self.doc,"r","old")
    def test_scope_mismatch_rejected(self):
        plan=plan_restore(self.journal,self.doc,"r","old")
        self.doc["account"]="other"
        self.journal.record("other","c",[Revision("r","old",b"original")])
        with self.assertRaises(ValueError): verify_restore(self.journal,plan,self.doc)
    def test_missing_revision_rejected(self):
        with self.assertRaises(KeyError): plan_restore(self.journal,self.doc,"r","missing")
    def test_tampered_plan_rejected(self):
        plan=plan_restore(self.journal,self.doc,"r","old")
        with self.assertRaises(ValueError):
            verify_restore(self.journal,dataclasses.replace(plan,payload_size=100),self.doc)
