# SPDX-License-Identifier: GPL-3.0-or-later
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from services.dav_policy.observatory import summarize

def snap(g, resources):
    return dict(account="private-account-xyz", collection="private-collection-xyz",
                generation=g, complete=True, resources=resources)

class ObservatoryTests(unittest.TestCase):
    def setUp(self):
        self.doc = {
            "base": snap("private-generation-b", {"private-resource": "private-rev-b"}),
            "local": snap("private-generation-l", {"private-resource": "private-rev-l"}),
            "remote": snap("private-generation-r", {"private-resource": "private-rev-r"}),
        }
    def test_conflict_is_content_free(self):
        s = summarize(self.doc)
        self.assertEqual(s["status"], "blocked")
        self.assertEqual(s["blocked_reason"], "unresolved_conflict")
        self.assertEqual(s["conflicts"], 1)
        self.assertEqual(s["applied_changes"], 0)
        self.assertNotIn("private-", json.dumps(s))
    def test_unchanged(self):
        self.doc["local"]["resources"] = self.doc["base"]["resources"].copy()
        self.doc["remote"]["resources"] = self.doc["base"]["resources"].copy()
        s = summarize(self.doc)
        self.assertEqual(s["status"], "unchanged")
        self.assertEqual(s["proposed_changes"], 0)
    def test_one_sided_pending(self):
        self.doc["remote"]["resources"] = self.doc["base"]["resources"].copy()
        s = summarize(self.doc)
        self.assertEqual(s["status"], "pending")
        self.assertEqual(s["action_counts"]["update_remote"], 1)
    def test_guardian_count(self):
        self.doc["local"]["resources"] = {}
        self.doc["remote"]["resources"] = self.doc["base"]["resources"].copy()
        self.assertEqual(summarize(self.doc)["blocked_reason"], "deletion_limit")
        s = summarize(self.doc, max_deletions=1)
        self.assertEqual(s["status"], "pending")
        self.assertEqual(s["proposed_deletions"], 1)
    def test_scope_and_completeness(self):
        for key, value in [("account","other"),("complete",False)]:
            d = copy.deepcopy(self.doc)
            d["remote"][key] = value
            with self.assertRaises(ValueError):
                summarize(d)
    def test_negative_threshold(self):
        with self.assertRaises(ValueError):
            summarize(self.doc,max_deletions=-1)
    def test_input_not_mutated(self):
        old = copy.deepcopy(self.doc)
        summarize(self.doc)
        self.assertEqual(old,self.doc)
    def test_cli_status_and_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"private-filename.json"
            p.write_text(json.dumps(self.doc))
            cmd=[sys.executable,"-m","apps.cli.observatory",str(p)]
            result=subprocess.run(cmd,capture_output=True,text=True,check=False)
            self.assertEqual(result.returncode,2)
            self.assertEqual(json.loads(result.stdout)["conflicts"],1)
            self.assertNotIn("private-",result.stdout+result.stderr)
            p.write_text('{"private-invalid":"private-value"}')
            result=subprocess.run(cmd,capture_output=True,text=True,check=False)
            self.assertEqual(result.returncode,3)
            self.assertEqual(result.stdout,"")
            self.assertNotIn("private-",result.stderr)
    def test_exact_output_keys(self):
        self.assertEqual(set(summarize(self.doc)),{"schema_version","source","status","blocked_reason","proposed_changes","proposed_deletions","conflicts","action_counts","applied_changes"})
