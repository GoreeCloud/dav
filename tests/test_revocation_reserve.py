# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import tempfile
import unittest
import sqlite3
from unittest.mock import patch
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.recovery import RecoveryJournal, Revision
from services.dav_policy.privacy import Grant, evaluate
from services.dav_policy.family_spaces import FamilyPolicyStore

class RevocationReserveTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"journal.sqlite"
        self.key=AESGCM.generate_key(bit_length=256)
        self.j=RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key))
        self.store=FamilyPolicyStore(self.j)
        self.store.create("a","c")
        self.grant=Grant("member","device",frozenset({"read"}),100)
    def grant_one(self):
        return self.store.add_grant("a","c","1",self.grant)
    def reopen(self,limit):
        return FamilyPolicyStore(RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key),max_stored_bytes=limit))
    def test_reserve_created_before_grant(self):
        self.grant_one()
        usage=self.j.usage()
        self.assertGreater(usage["reserved_revocation_bytes"],0)
        self.assertEqual(usage["reserved_revocation_slots"],1)
    def test_revocation_at_logical_capacity(self):
        self.grant_one()
        usage=self.j.usage()
        limit=usage["stored_payload_bytes"]+usage["reserved_revocation_bytes"]
        s=self.reopen(limit)
        with self.assertRaises(ValueError):
            s.journal.record("a","c",[Revision("r","v",b"x")])
        revoked=s.revoke_grant("a","c","2","member","device")
        self.assertTrue(revoked.grants[0].revoked)
        self.assertEqual(s.journal.usage()["reserved_revocation_bytes"],0)
        self.assertLessEqual(s.journal.usage()["stored_payload_bytes"],limit)
        self.assertFalse(evaluate(revoked,account="a",collection="c",revision="3",
            actor="member",device="device",action="read",now=1).allowed)
    def test_revoke_after_lowering_budget(self):
        self.grant_one()
        s=self.reopen(1)
        p=s.revoke_grant("a","c","2","member","device")
        self.assertTrue(p.grants[0].revoked)
        self.assertEqual(self.reopen(1).current("a","c"),p)
    def test_multiple_revocations_reserved(self):
        self.grant_one()
        self.store.add_grant("a","c","2",Grant("other","d",frozenset({"write"}),200))
        u=self.j.usage()
        s=self.reopen(u["stored_payload_bytes"]+u["reserved_revocation_bytes"])
        s.revoke_grant("a","c","3","member","device")
        self.assertEqual(s.journal.usage()["reserved_revocation_slots"],1)
        p=s.revoke_grant("a","c","4","other","d")
        self.assertTrue(all(g.revoked for g in p.grants))
        self.assertEqual(s.journal.usage()["reserved_revocation_slots"],0)
    def test_insufficient_reserve_blocks_grant(self):
        u=self.j.usage()
        s=self.reopen(u["stored_payload_bytes"]+100)
        with self.assertRaises(ValueError): s.add_grant("a","c","1",self.grant)
        self.assertEqual(s.current("a","c").revision,"1")
        self.assertEqual(s.journal.usage()["reserved_revocation_slots"],0)
    def test_reserved_history_slots(self):
        with patch("services.dav_policy.family_spaces.MAX_RECORDS",2):
            with self.assertRaises(ValueError): self.grant_one()
        with patch("services.dav_policy.family_spaces.MAX_RECORDS",3):
            self.grant_one()
            p=self.store.revoke_grant("a","c","2","member","device")
            self.assertTrue(p.grants[0].revoked)
    def test_missing_reservation_rejected(self):
        self.grant_one()
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM family_revocation_reserve")
        with self.assertRaises(ValueError): self.store.current("a","c")
    def test_transaction_rollback(self):
        self.grant_one()
        before=self.j.usage()
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TRIGGER fixture_abort BEFORE UPDATE ON family_revocation_reserve BEGIN SELECT RAISE(ABORT,'fixture failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.revoke_grant("a","c","2","member","device")
        self.assertEqual(self.j.usage(),before)
        self.assertEqual(self.store.current("a","c").revision,"2")
