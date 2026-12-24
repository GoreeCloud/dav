# SPDX-License-Identifier: GPL-3.0-or-later
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from services.dav_policy.snapshots import (
    MAX_INPUT_BYTES, Snapshot, parse_document, preview_document
)

def envelope(resources=None, **changes):
    return dict(account="synthetic-account", collection="synthetic-collection",
                generation="g1", complete=True, resources=resources or {}, **{}) | changes

def document():
    return {k: envelope({"x":"v1"}) for k in ("base", "local", "remote")}

class SnapshotTests(unittest.TestCase):
    def test_unchanged(self):
        self.assertFalse(preview_document(document()).blocked)
    def test_incomplete(self):
        data=document()
        data["remote"]["complete"]=False
        with self.assertRaises(ValueError): preview_document(data)
    def test_missing_completeness(self):
        data=document()
        del data["local"]["complete"]
        with self.assertRaises(ValueError): preview_document(data)
    def test_non_boolean_completeness(self):
        data=document()
        data["base"]["complete"]=1
        with self.assertRaises(ValueError): preview_document(data)
    def test_account_mismatch(self):
        data=document()
        data["remote"]["account"]="other"
        with self.assertRaises(ValueError): preview_document(data)
    def test_collection_mismatch(self):
        data=document()
        data["remote"]["collection"]="other"
        with self.assertRaises(ValueError): preview_document(data)
    def test_missing_generation(self):
        data=document()
        del data["base"]["generation"]
        with self.assertRaises(ValueError): preview_document(data)
    def test_duplicate_json_member(self):
        with self.assertRaises(ValueError): parse_document(b'{"base":{"resources":{"x":"1","x":"2"}}}')
    def test_unknown_field(self):
        data=document()
        data["local"]["extra"]=1
        with self.assertRaises(ValueError): preview_document(data)
    def test_invalid_resource_map(self):
        data=document()
        data["local"]["resources"]=[]
        with self.assertRaises(ValueError): preview_document(data)
    def test_control_identifier(self):
        with self.assertRaises(ValueError): Snapshot.parse(envelope({"x\n":"r1"}))
    def test_immutable_copy(self):
        data=envelope({"x":"v1"})
        snapshot=Snapshot.parse(data)
        data["resources"]["x"]="v2"
        self.assertEqual(snapshot.resources["x"],"v1")
        with self.assertRaises(TypeError): snapshot.resources["x"]="v3"
    def test_limit_default_zero(self):
        data=document()
        data["local"]["resources"]={}
        self.assertEqual(preview_document(data).reason,"deletion_limit")
    def test_explicit_limit(self):
        data=document()
        data["local"]["resources"]={}
        self.assertFalse(preview_document(data,max_deletions=1).blocked)
    def test_input_bound(self):
        with self.assertRaises(ValueError): parse_document(b" "*(MAX_INPUT_BYTES+1))
    def test_bad_encoding(self):
        with self.assertRaises(ValueError): parse_document(b"\xff")
    def test_cli_exit_codes_and_redacted_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"synthetic.json"
            data=document()
            for expected in (0,2,3):
                if expected==2: data["local"]["resources"]={}
                if expected==3: data["remote"]["account"]="private-marker"
                path.write_text(json.dumps(data))
                result=subprocess.run([sys.executable,"-m","apps.cli.preview",str(path)],
                                      capture_output=True,text=True)
                self.assertEqual(result.returncode,expected)
                self.assertNotIn("private-marker",result.stderr)
                if expected==3: self.assertEqual(result.stdout,"")
