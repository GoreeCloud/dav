# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import tempfile
import unittest
import sqlite3
import hashlib
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.recovery import RecoveryJournal
from services.dav_policy.privacy import Grant, evaluate
from services.dav_policy.family_spaces import FamilyPolicyStore

class FamilyPolicyTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"journal.sqlite"
        self.key=AESGCM.generate_key(bit_length=256)
        self.j=RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key))
        self.store=FamilyPolicyStore(self.j)
        self.grant=Grant("synthetic-member","device",frozenset({"read"}),100)
        self.store.create("owner","collection")
    def add(self):
        return self.store.add_grant("owner","collection","1",self.grant)
    def decision(self,p,revision):
        return evaluate(p,account="owner",collection="collection",revision=revision,
                        actor=self.grant.actor,device="device",action="read",now=1)
    def test_reopen_and_revoke(self):
        p=self.add()
        self.assertTrue(self.decision(p,"2").allowed)
        reopened=FamilyPolicyStore(RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key)))
        self.assertEqual(reopened.current("owner","collection"),p)
        revoked=reopened.revoke_grant("owner","collection","2",self.grant.actor,"device")
        self.assertEqual(revoked.revision,"3")
        self.assertEqual(self.decision(revoked,"2").reason,"stale_policy")
        self.assertEqual(self.decision(revoked,"3").reason,"revoked")
        self.assertNotIn(b"synthetic-member",self.path.read_bytes())
    def test_initial_default_deny(self):
        self.assertFalse(self.decision(self.store.current("owner","collection"),"1").allowed)
    def test_stale_writer(self):
        self.add()
        with self.assertRaises(ValueError): self.add()
        self.assertEqual(self.store.current("owner","collection").revision,"2")
    def test_duplicate_scope(self):
        with self.assertRaises(ValueError): self.store.create("owner","collection")
    def test_wrong_scope(self):
        with self.assertRaises(KeyError): self.store.current("other","collection")
        with self.assertRaises(KeyError): self.store.add_grant("owner","other","1",self.grant)
    def test_duplicate_grant(self):
        self.add()
        with self.assertRaises(ValueError): self.store.add_grant("owner","collection","2",self.grant)
    def test_unknown_revoke(self):
        with self.assertRaises(ValueError): self.store.revoke_grant("owner","collection","1","missing","device")
    def test_history_and_no_reactivation(self):
        self.add()
        self.store.revoke_grant("owner","collection","2",self.grant.actor,"device")
        with self.assertRaises(ValueError): self.store.add_grant("owner","collection","3",self.grant)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM family_policies").fetchone()[0],3)
    def test_tamper_rejected(self):
        self.add()
        with sqlite3.connect(self.path) as db:
            data=db.execute("SELECT payload FROM family_policies WHERE version=2").fetchone()[0]
            data=data[:-1]+bytes([data[-1]^1])
            db.execute("UPDATE family_policies SET payload=?,digest=? WHERE version=2",(data,hashlib.sha256(data).hexdigest()))
        with self.assertRaises(ValueError): self.store.current("owner","collection")
    def test_capacity_rollback(self):
        used=self.j.usage()["stored_payload_bytes"]
        limited=FamilyPolicyStore(RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key),max_stored_bytes=used))
        with self.assertRaises(ValueError): limited.add_grant("owner","collection","1",self.grant)
        self.assertEqual(limited.current("owner","collection").revision,"1")
    def test_plaintext_rejected(self):
        with self.assertRaises(ValueError): FamilyPolicyStore(RecoveryJournal(self.path.parent/"plain.sqlite"))
