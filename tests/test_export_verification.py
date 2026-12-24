# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.recovery import RecoveryJournal, Revision
from services.dav_policy.portability import (
    export_snapshot, verify_export, MAX_ARCHIVE_BYTES, _entry
)

class ExportVerificationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.journal=RecoveryJournal(Path(temp.name)/"journal.sqlite",
            codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256)))
        self.doc=dict(account="a",collection="c",generation="g",complete=True,
                      resources={"event":"1","contact":"2"})
        self.journal.record("a","c",[Revision("event","1",b"event"),
                                       Revision("contact","2",b"contact")])
        self.raw=export_snapshot(self.journal,self.doc)

    def repack(self, change):
        with ZipFile(io.BytesIO(self.raw)) as z:
            entries=[(n,z.read(n)) for n in z.namelist()]
        output=io.BytesIO()
        with ZipFile(output,"w") as z:
            for name, data in change(entries):
                _entry(z,name,data)
        return output.getvalue()

    def test_success(self):
        result=verify_export(self.raw,self.doc)
        self.assertEqual((result.resource_count,result.payload_bytes),(2,12))
        self.assertFalse(result.external_digest_matched)
        self.assertEqual(result.archive_sha256,hashlib.sha256(self.raw).hexdigest())

    def test_trusted_digest(self):
        self.assertTrue(verify_export(self.raw,self.doc,
            expected_sha256=hashlib.sha256(self.raw).hexdigest()).external_digest_matched)
        with self.assertRaises(ValueError):
            verify_export(self.raw,self.doc,expected_sha256="0"*64)

    def test_wrong_scope_or_revision(self):
        for field in ("account","collection","generation"):
            with self.assertRaises(ValueError):
                verify_export(self.raw,{**self.doc,field:"other"})
        with self.assertRaises(ValueError):
            verify_export(self.raw,{**self.doc,"resources":{"event":"3","contact":"2"}})

    def test_payload_checksum(self):
        bad=self.repack(lambda e:[(n,b"altered" if n.endswith("0000.bin") else d) for n,d in e])
        with self.assertRaises(ValueError):verify_export(bad,self.doc)

    def test_extra_and_missing_entries(self):
        for transform in (lambda e:e+[("extra.bin",b"x")],lambda e:e[:-1]):
            with self.assertRaises(ValueError):verify_export(self.repack(transform),self.doc)

    def test_unexpected_entry_path(self):
        bad=self.repack(lambda e:[("other.bin" if n.endswith("0000.bin") else n,d) for n,d in e])
        with self.assertRaises(ValueError):verify_export(bad,self.doc)

    def test_truncated_and_trailing_bytes(self):
        for bad in (self.raw[:-10],self.raw+b"extra"):
            with self.assertRaises(ValueError):verify_export(bad,self.doc)

    def test_noncanonical_manifest(self):
        bad=self.repack(lambda e:[(n,json.dumps(json.loads(d),indent=2).encode()
                                   if n=="manifest.json" else d) for n,d in e])
        with self.assertRaises(ValueError):verify_export(bad,self.doc)

    def test_compressed_entries_rejected(self):
        output=io.BytesIO()
        with ZipFile(io.BytesIO(self.raw)) as original, ZipFile(output,"w",compression=ZIP_DEFLATED) as z:
            for n in original.namelist():z.writestr(n,original.read(n))
        with self.assertRaises(ValueError):verify_export(output.getvalue(),self.doc)

    def test_bounds_and_type(self):
        for raw in (bytearray(self.raw),b"x"*(MAX_ARCHIVE_BYTES+1)):
            with self.assertRaises(ValueError):verify_export(raw,self.doc)

    def test_empty_collection(self):
        doc={**self.doc,"resources":{}}
        result=verify_export(export_snapshot(self.journal,doc),doc)
        self.assertEqual((result.resource_count,result.payload_bytes),(0,0))

    def test_verification_does_not_mutate_journal(self):
        before=self.journal.usage()
        verify_export(self.raw,self.doc)
        self.assertEqual(self.journal.usage(),before)
