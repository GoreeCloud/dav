# SPDX-License-Identifier: GPL-3.0-or-later
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from services.dav_policy import preview
from services.dav_policy.snapshots import Snapshot, preview_document
from services.dav_policy.identifiers import validate_identifier

def document():
    s = dict(account="a", collection="c", generation="g", complete=True, resources={"r":"v"})
    return {k:dict(s,resources=dict(s["resources"])) for k in ("base","local","remote")}

class IdentifierTests(unittest.TestCase):
    def test_invalid_unicode(self):
        for c in ("\ud800", "\udfff", "\u0085", "\u009f", "\u202e", "\u2066", "\u061c"):
            with self.subTest(character=ascii(c)):
                with self.assertRaises(ValueError): validate_identifier("a"+c)
    def test_opaque_unicode_preserved(self):
        for value in ("café", "家族", "👩‍💻", "e\u0301", "é"):
            self.assertEqual(validate_identifier(value),value)
        self.assertNotEqual(validate_identifier("e\u0301"),validate_identifier("é"))
    def test_direct_preview_consistent(self):
        for value in (" ", "x\ud800", "x\u202e", "x"*1025):
            with self.assertRaises(ValueError): preview({}, {value:"v"}, {})
            with self.assertRaises(ValueError): preview({}, {"r":value}, {})
    def test_snapshot_scope_and_values(self):
        for field in ("account","collection","generation"):
            d=document()
            d["remote"][field]="x\ud800"
            with self.assertRaises(ValueError): preview_document(d)
        d=document()
        d["remote"]["resources"]={"r":"v\u0085"}
        with self.assertRaises(ValueError): preview_document(d)
    def test_cli_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.json"
            d=document()
            d["remote"]["resources"]={"synthetic-private\ud800":"v"}
            p.write_text(json.dumps(d),encoding="utf-8")
            for module in ("apps.cli.preview","apps.cli.observatory"):
                r=subprocess.run([sys.executable,"-m",module,str(p)],capture_output=True,text=True)
                self.assertEqual(r.returncode,3)
                self.assertEqual(r.stdout,"")
                self.assertNotIn("synthetic-private",r.stderr)
    def test_no_normalization_merges_distinct_resources(self):
        d=document()
        for s in d.values(): s["resources"]={"e\u0301":"1","é":"2"}
        self.assertEqual(len(Snapshot.parse(d["base"]).resources),2)
        self.assertFalse(preview_document(d).blocked)
