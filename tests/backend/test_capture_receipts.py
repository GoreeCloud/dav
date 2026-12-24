# SPDX-License-Identifier: GPL-3.0-or-later
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.dav_observation import Observation
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.recovery import RecoveryJournal, Revision
from services.dav_policy.observation_history import record_observation, verify_observation_receipt
from services.dav_policy.snapshots import Snapshot

class ReceiptTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256))
        self.j=RecoveryJournal(self.root/"journal.sqlite",codec=self.codec)
        rows=tuple(Revision(n,'"'+sha256(b).hexdigest()+'"',b) for n,b in
                   (("a.ics",b"synthetic a"),("b.ics",b"synthetic b")))
        self.obs=Observation("fixture","calendar",'"'+'0'*64+'"',rows)
    def save(self,obs=None,j=None):
        return record_observation(j or self.j,obs or self.obs,account="fixture",collection="calendar")
    def verify(self,rid,j=None,collection="calendar"):
        return verify_observation_receipt(j or self.j,account="fixture",collection=collection,receipt_id=rid)
    def test_reopen_and_verify(self):
        rid=self.save()
        reopened=RecoveryJournal(self.j.path,codec=self.codec)
        doc=self.verify(rid,reopened)
        self.assertEqual(doc["observed_count"],2)
        self.assertEqual(doc["payload_bytes"],22)
        self.assertFalse(doc["complete"])
        self.assertEqual(reopened.usage()["observation_receipt_count"],1)
        with self.assertRaises(ValueError): Snapshot.parse(doc)
    def test_idempotence_and_order(self):
        rid=self.save()
        before=self.j.usage()
        self.assertEqual(self.save(replace(self.obs,revisions=self.obs.revisions[::-1])),rid)
        self.assertEqual(self.j.usage(),before)
    def test_distinct_generation(self):
        rid=self.save()
        self.assertNotEqual(rid,self.save(replace(self.obs,generation='"'+'1'*64+'"')))
        self.assertEqual(self.j.usage()["revision_count"],2)
        self.assertEqual(self.j.usage()["observation_receipt_count"],2)
    def test_empty_receipt_does_not_remove_history(self):
        self.save()
        rid=self.save(replace(self.obs,revisions=()))
        self.assertEqual(self.verify(rid)["observed_count"],0)
        self.assertEqual(self.j.usage()["revision_count"],2)
    def test_wrong_scope(self):
        rid=self.save()
        with self.assertRaises(KeyError): self.verify(rid,collection="other")
    def test_receipt_quota_rolls_back_revisions(self):
        # Both encrypted revision payloads fit, but not the receipt.
        j=RecoveryJournal(self.root/"limited.sqlite",codec=self.codec,max_stored_bytes=80)
        with self.assertRaises(ValueError): self.save(j=j)
        self.assertEqual(j.usage()["revision_count"],0)
        self.assertEqual(j.usage()["observation_receipt_count"],0)
    def test_missing_revision_rejected(self):
        rid=self.save()
        with sqlite3.connect(self.j.path) as db:
            db.execute("DELETE FROM revisions WHERE resource='b.ics'")
        with self.assertRaises(KeyError): self.verify(rid)
    def test_receipt_corruption_detected(self):
        rid=self.save()
        with sqlite3.connect(self.j.path) as db:
            db.execute("UPDATE observation_receipts SET digest=?",("0"*64,))
        with self.assertRaises(ValueError): self.verify(rid)
    def test_invalid_observation_leaves_no_receipt(self):
        bad=replace(self.obs,revisions=(self.obs.revisions[0],replace(self.obs.revisions[1],payload=b"changed")))
        with self.assertRaises(ValueError): self.save(bad)
        self.assertEqual(self.j.usage()["observation_receipt_count"],0)
        self.assertEqual(self.j.usage()["revision_count"],0)

if __name__=="__main__":
    unittest.main()
