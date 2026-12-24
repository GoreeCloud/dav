# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import sqlite3
import tempfile
import unittest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.recovery import RecoveryJournal
from services.dav_policy.privacy import Grant
from services.dav_policy.family_spaces import FamilyPolicyStore
from services.dav_policy.policy_gate import FixturePolicyGate

class PendingRevocationTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"fixture.sqlite"
        self.key=AESGCM.generate_key(bit_length=256)
        self.store=self.reopen()
        self.store.create("a","c")
        self.store.add_grant("a","c","1",Grant("member","device",frozenset({"read"}),100))
        self.req=dict(account="a",collection="c",revision="2",actor="member",device="device",action="read",now=1)
    def reopen(self):
        return FamilyPolicyStore(RecoveryJournal(self.path,codec=FixturePayloadCodec(self.key)))
    def stage(self):
        self.store.stage_revocation("a","c","2","member","device")
    def test_pending_denies_across_restart(self):
        self.stage()
        gate=FixturePolicyGate(self.reopen())
        self.assertFalse(gate.authorize(**self.req).allowed)
        self.assertEqual(self.reopen().current("a","c").revision,"2")
    def test_finish_and_clear_atomically(self):
        self.stage()
        p=self.reopen().finish_revocation("a","c")
        self.assertTrue(p.grants[0].revoked)
        self.assertEqual(FixturePolicyGate(self.reopen()).authorize(**(self.req|{"revision":"3"})).reason,"revoked")
    def test_failure_keeps_intent_across_restart(self):
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TRIGGER fail_fixture BEFORE INSERT ON family_policies BEGIN SELECT RAISE(ABORT,'fixture failure'); END")
        gate=FixturePolicyGate(self.store)
        self.assertFalse(gate.revoke(account="a",collection="c",expected_revision="2",actor="member",device="device"))
        self.assertFalse(FixturePolicyGate(self.reopen()).authorize(**self.req).allowed)
        with sqlite3.connect(self.path) as db:
            db.execute("DROP TRIGGER fail_fixture")
        self.assertTrue(self.reopen().finish_revocation("a","c").grants[0].revoked)
    def test_pending_blocks_other_mutations(self):
        self.stage()
        with self.assertRaises(ValueError):
            self.store.add_grant("a","c","2",Grant("other","d",frozenset({"read"}),100))
        with self.assertRaises(ValueError):
            self.store.revoke_grant("a","c","2","member","device")
    def test_same_intent_idempotent(self):
        self.stage(); self.stage()
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM family_pending_revocations").fetchone()[0],1)
    def test_conflicting_intent_rejected(self):
        self.stage()
        with self.assertRaises(ValueError):
            self.store.stage_revocation("a","c","2","other","device")
    def test_clear_failure_rolls_back_policy(self):
        self.stage()
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TRIGGER fail_clear BEFORE DELETE ON family_pending_revocations BEGIN SELECT RAISE(ABORT,'fixture failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.finish_revocation("a","c")
        self.assertEqual(self.store.current("a","c").revision,"2")
        self.assertFalse(FixturePolicyGate(self.reopen()).authorize(**self.req).allowed)
    def test_missing_intent_does_not_change_policy(self):
        with self.assertRaises(KeyError):
            self.store.finish_revocation("a","c")
        self.assertTrue(FixturePolicyGate(self.store).authorize(**self.req).allowed)

    def test_finish_cannot_consume_different_intent(self):
        self.stage()
        with self.assertRaises(ValueError):
            self.store.finish_revocation("a","c",requested=("2","other","device"))
        self.assertEqual(self.store.current("a","c").revision,"2")
        self.assertFalse(FixturePolicyGate(self.reopen()).authorize(**self.req).allowed)
        self.assertTrue(self.store.finish_revocation("a","c",requested=("2","member","device")).grants[0].revoked)
