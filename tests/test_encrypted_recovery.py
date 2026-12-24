# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.recovery import RecoveryJournal, Revision
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.restore import plan_restore, verify_restore

class EncryptedRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"fixture.sqlite"
        self.key=AESGCM.generate_key(bit_length=256)
        self.codec=FixturePayloadCodec(self.key)
        self.journal=RecoveryJournal(self.path,codec=self.codec)
        self.payload=b"synthetic-content-not-for-plaintext-storage"
    def test_encrypted_reopen(self):
        self.journal.record("a","c",[Revision("r","v",self.payload)])
        self.assertNotIn(self.payload,self.path.read_bytes())
        reopened=RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key))
        self.assertEqual(reopened.recover("a","c","r","v"),self.payload)
    def test_wrong_key(self):
        with self.assertRaises(ValueError):
            RecoveryJournal(self.path,codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256)))
    def test_wrong_mode(self):
        with self.assertRaises(ValueError): RecoveryJournal(self.path)
    def test_ciphertext_tamper_with_recomputed_checksum(self):
        self.journal.record("a","c",[Revision("r","v",self.payload)])
        with sqlite3.connect(self.path) as db:
            stored=db.execute("SELECT payload FROM revisions").fetchone()[0]
            changed=stored[:-1]+bytes([stored[-1]^1])
            db.execute("UPDATE revisions SET payload=?,digest=?",(changed,hashlib.sha256(changed).hexdigest()))
        with self.assertRaises(ValueError): self.journal.recover("a","c","r","v")
    def test_scope_binding(self):
        self.journal.record("a","c",[Revision("r","v",self.payload)])
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE revisions SET account='b'")
        with self.assertRaises(ValueError): self.journal.recover("b","c","r","v")
    def test_idempotence_and_atomic_collision(self):
        r=Revision("r","v",self.payload)
        self.journal.record("a","c",[r,r])
        with self.assertRaises(ValueError):
            self.journal.record("a","c",[Revision("new","v",b"new"),Revision("r","v",b"other")])
        with self.assertRaises(KeyError): self.journal.recover("a","c","new","v")
        self.assertEqual(self.journal.recover("a","c","r","v"),self.payload)
    def test_distinct_ciphertexts(self):
        self.journal.record("a","c",[Revision("r","v",self.payload),Revision("r","v2",self.payload)])
        with sqlite3.connect(self.path) as db:
            rows=db.execute("SELECT payload FROM revisions").fetchall()
        self.assertNotEqual(rows[0],rows[1])
    def test_plaintext_database_not_implicitly_migrated(self):
        path=self.path.parent/"legacy.sqlite"
        plain=RecoveryJournal(path)
        plain.record("a","c",[Revision("r","v",self.payload)])
        with self.assertRaises(ValueError): RecoveryJournal(path,codec=self.codec)
        self.assertEqual(plain.recover("a","c","r","v"),self.payload)
    def test_bad_key_length(self):
        with self.assertRaises(ValueError): FixturePayloadCodec(b"short")

    def test_encrypted_restore_preview(self):
        self.journal.record("a","c",[Revision("r","v",self.payload), Revision("r","new",b"newer")])
        current={"account":"a","collection":"c","generation":"g1","complete":True,"resources":{"r":"new"}}
        plan=plan_restore(self.journal,current,"r","v")
        reopened=RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key))
        self.assertEqual(verify_restore(reopened,plan,current),self.payload)
        self.assertEqual(reopened.recover("a","c","r","new"),b"newer")
        current["generation"]="g2"
        with self.assertRaises(ValueError):
            verify_restore(reopened,plan,current)
    def test_scope_relabel_revision(self):
        self.journal.record("a","c",[Revision("r","v",self.payload)])
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE revisions SET revision='another'")
        with self.assertRaises(ValueError):
            self.journal.recover("a","c","r","another")
