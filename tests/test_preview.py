# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from services.dav_policy import preview

class PreviewTests(unittest.TestCase):
    def test_unchanged(self):
        self.assertEqual(preview({"a":"1"},{"a":"1"},{"a":"1"}).changes,())
    def test_create_remote(self):
        self.assertEqual(preview({},{"a":"1"},{}).changes[0].action,"create_remote")
    def test_create_local(self):
        self.assertEqual(preview({}, {}, {"a":"1"}).changes[0].action,"create_local")
    def test_update_remote(self):
        self.assertEqual(preview({"a":"1"},{"a":"2"},{"a":"1"}).changes[0].action,"update_remote")
    def test_update_local(self):
        self.assertEqual(preview({"a":"1"},{"a":"1"},{"a":"2"}).changes[0].action,"update_local")
    def test_conflict_retains_versions(self):
        result=preview({"a":"1"},{"a":"2"},{"a":"3"})
        self.assertTrue(result.blocked)
        self.assertEqual((result.changes[0].base,result.changes[0].local,result.changes[0].remote),("1","2","3"))
    def test_delete_edit_conflict(self):
        self.assertEqual(preview({"a":"1"},{},{"a":"2"}).reason,"unresolved_conflict")
    def test_guardian(self):
        result=preview({"a":"1","b":"2"},{},{"a":"1","b":"2"},max_deletions=1)
        self.assertEqual(result.reason,"deletion_limit")
    def test_exact_threshold(self):
        self.assertFalse(preview({"a":"1"},{},{"a":"1"},max_deletions=1).blocked)
    def test_invalid_threshold(self):
        with self.assertRaises(ValueError): preview({}, {}, {}, max_deletions=-1)
    def test_invalid_revision(self):
        with self.assertRaises(ValueError): preview({},{"a":""},{})
    def test_non_mutation_and_order(self):
        base={"b":"1","a":"1"}; local={"b":"2","a":"2"}; remote=dict(base)
        result=preview(base,local,remote)
        self.assertEqual([c.resource for c in result.changes],["a","b"])
        self.assertEqual(base,remote)
        self.assertEqual(local,{"b":"2","a":"2"})
