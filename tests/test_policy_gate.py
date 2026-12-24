# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import hashlib
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.recovery import RecoveryJournal
from services.dav_policy.privacy import Grant
from services.dav_policy.family_spaces import FamilyPolicyStore
from services.dav_policy.policy_gate import FixturePolicyGate

class GateTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"fixture.sqlite"
        self.j=RecoveryJournal(self.path,codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256)))
        self.store=FamilyPolicyStore(self.j)
        self.store.create("owner","collection")
        self.store.add_grant("owner","collection","1",Grant("member","device",frozenset({"read"}),100))
        self.gate=FixturePolicyGate(self.store)
        self.request=dict(account="owner",collection="collection",revision="2",
                          actor="member",device="device",action="read",now=1)
    def decision(self, **changes):
        return self.gate.authorize(**(self.request|changes))
    def revoke(self):
        return self.gate.revoke(account="owner",collection="collection",expected_revision="2",actor="member",device="device")
    def test_fresh_read_each_time(self):
        with patch.object(self.store,"current",wraps=self.store.current) as current:
            self.assertTrue(self.decision().allowed)
            self.assertTrue(self.decision().allowed)
            self.assertEqual(current.call_count,2)
    def test_external_revocation_no_cache(self):
        self.assertTrue(self.decision().allowed)
        self.store.revoke_grant("owner","collection","2","member","device")
        self.assertEqual(self.decision().reason,"stale_policy")
        self.assertEqual(self.decision(revision="3").reason,"revoked")
    def test_gate_revocation(self):
        self.assertTrue(self.revoke())
        self.assertFalse(self.decision().allowed)
        self.assertFalse(self.gate.suspended)
    def test_failed_write_quarantines(self):
        self.assertTrue(self.decision().allowed)
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TRIGGER fixture_abort BEFORE INSERT ON family_policies BEGIN SELECT RAISE(ABORT,'synthetic secret'); END")
        self.assertFalse(self.revoke())
        self.assertEqual(self.store.current("owner","collection").revision,"2")
        self.assertTrue(self.gate.suspended)
        self.assertEqual(self.decision().reason,"policy_gate_suspended")
        self.assertFalse(self.revoke())
    def test_read_error_quarantines_after_recovery(self):
        self.assertTrue(self.decision().allowed)
        with patch.object(self.store,"current",side_effect=sqlite3.OperationalError("synthetic secret")):
            self.assertEqual(self.decision().reason,"policy_unavailable")
        self.assertTrue(self.gate.suspended)
        self.assertFalse(self.decision().allowed)
    def test_missing_scope_never_grants(self):
        self.assertFalse(self.decision(collection="missing").allowed)
        self.assertFalse(self.gate.suspended)
    def test_corrupted_ciphertext_denied(self):
        with sqlite3.connect(self.path) as db:
            v=db.execute("SELECT payload FROM family_policies WHERE version=2").fetchone()[0]
            v=v[:-1]+bytes([v[-1]^1])
            db.execute("UPDATE family_policies SET payload=?,digest=? WHERE version=2",(v,hashlib.sha256(v).hexdigest()))
        self.assertEqual(self.decision().reason,"policy_unavailable")
        self.assertTrue(self.gate.suspended)
    def test_reservation_loss_denied(self):
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM family_revocation_reserve")
        self.assertFalse(self.decision().allowed)
        self.assertTrue(self.gate.suspended)
    def test_invalid_action_and_time_denied(self):
        self.assertFalse(self.decision(action="unknown").allowed)
        self.assertFalse(self.decision(now=True).allowed)
        self.assertTrue(self.decision().allowed)
    def test_scope_device_and_expiry(self):
        for changes in ({"account":"other"},{"device":"other"},{"now":100},{"revision":"1"}):
            self.assertFalse(self.decision(**changes).allowed)
    def test_suspension_does_not_read(self):
        with patch.object(self.store,"current",side_effect=OSError("synthetic failure")):
            self.assertFalse(self.decision().allowed)
        with patch.object(self.store,"current",wraps=self.store.current) as current:
            self.assertFalse(self.decision().allowed)
            current.assert_not_called()
