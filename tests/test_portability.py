# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile, ZIP_STORED

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.recovery import RecoveryJournal, Revision, MAX_PAYLOAD
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.portability import export_snapshot, MAX_EXPORT_RESOURCES

class PortabilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "journal.sqlite"
        self.journal = RecoveryJournal(self.path, codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256)))
        self.payloads = {"event": b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n",
                         "../contact": b"BEGIN:VCARD\r\nVERSION:4.0\r\nFN:Synthetic\r\nEND:VCARD\r\n"}
        self.doc = dict(account="fixture-account", collection="fixture-collection",
                        generation="fixture-generation", complete=True,
                        resources={name:"v1" for name in self.payloads})
        self.journal.record("fixture-account", "fixture-collection",
                            [Revision(name,"v1",data) for name,data in self.payloads.items()])

    def test_payload_roundtrip_and_safe_paths(self):
        result = export_snapshot(self.journal, self.doc)
        with ZipFile(BytesIO(result)) as archive:
            self.assertEqual(archive.namelist(), ["manifest.json","resources/0000.bin","resources/0001.bin"])
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["generation"], self.doc["generation"])
            for item in manifest["resources"]:
                payload = archive.read(item["path"])
                self.assertEqual(payload, self.payloads[item["resource"]])
                self.assertEqual(item["sha256"], hashlib.sha256(payload).hexdigest())
                self.assertEqual(item["size"], len(payload))
            for info in archive.infolist():
                self.assertEqual(info.compress_type,ZIP_STORED)
        self.assertEqual(self.journal.usage()["revision_count"],2)

    def test_deterministic_order(self):
        first = export_snapshot(self.journal,self.doc)
        self.doc["resources"] = dict(reversed(list(self.doc["resources"].items())))
        self.assertEqual(first,export_snapshot(self.journal,self.doc))

    def test_missing_revision_rejected(self):
        self.doc["resources"]["event"] = "absent"
        with self.assertRaises(KeyError):
            export_snapshot(self.journal,self.doc)

    def test_scope_mismatch_rejected(self):
        self.doc["collection"]="other"
        with self.assertRaises(KeyError):
            export_snapshot(self.journal,self.doc)

    def test_incomplete_rejected(self):
        self.doc["complete"]=False
        with self.assertRaises(ValueError):
            export_snapshot(self.journal,self.doc)

    def test_resource_limit(self):
        self.doc["resources"]={f"r{i}":"v" for i in range(MAX_EXPORT_RESOURCES+1)}
        with self.assertRaises(ValueError):
            export_snapshot(self.journal,self.doc)

    def test_payload_limit(self):
        self.doc["resources"]={f"r{i}":"v" for i in range(9)}
        for name in self.doc["resources"]:
            self.journal.record("fixture-account","fixture-collection",[Revision(name,"v",b"x"*MAX_PAYLOAD)])
        with self.assertRaises(ValueError):
            export_snapshot(self.journal,self.doc)

    def test_plaintext_journal_rejected(self):
        plain=RecoveryJournal(self.path.parent/"plain.sqlite")
        with self.assertRaises(ValueError):
            export_snapshot(plain,self.doc)

    def test_empty_snapshot(self):
        self.doc["resources"]={}
        with ZipFile(BytesIO(export_snapshot(self.journal,self.doc))) as z:
            self.assertEqual(z.namelist(),["manifest.json"])
            self.assertEqual(json.loads(z.read("manifest.json"))["resources"],[])

    def test_historical_selection(self):
        self.journal.record("fixture-account","fixture-collection",[Revision("event","v2",b"newer")])
        with ZipFile(BytesIO(export_snapshot(self.journal,self.doc))) as z:
            record=next(r for r in json.loads(z.read("manifest.json"))["resources"] if r["resource"]=="event")
            self.assertEqual(z.read(record["path"]),self.payloads["event"])
