# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import hashlib
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.recovery import RecoveryJournal, Revision
from services.dav_policy.family_spaces import FamilyPolicyStore
from services.dav_policy.policy_gate import FixturePolicyGate
from services.dav_policy.privacy import Grant

class GuardedRecoveryTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"fixture.sqlite"
        self.j=RecoveryJournal(self.path,codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256)))
        self.store=FamilyPolicyStore(self.j)
        self.store.create("a","c")
        self.store.add_grant("a","c","1",Grant("member","device",frozenset({"recover"}),100))
        self.store.add_grant("a","c","2",Grant("reader","phone",frozenset({"read"}),100))
        self.j.record("a","c",[Revision("resource","r1",b"synthetic history")])
        self.gate=FixturePolicyGate(self.store)
        self.req=dict(account="a",collection="c",policy_revision="3",actor="member",device="device",resource="resource",resource_revision="r1",now=1)
    def read(self,**changes):
        return self.gate.recover_revision(**(self.req|changes))
    def test_explicit_recovery(self):
        d,p=self.read()
        self.assertTrue(d.allowed)
        self.assertEqual(p,b"synthetic history")
    def test_same_database_transaction(self):
        with patch.object(self.store,"_current_in",wraps=self.store._current_in) as current, patch.object(self.j,"_recover_in",wraps=self.j._recover_in) as read:
            self.assertTrue(self.read()[0].allowed)
            self.assertIs(current.call_args.args[0],read.call_args.args[0])
    def test_read_permission_insufficient(self):
        with patch.object(self.j,"_recover_in",wraps=self.j._recover_in) as read:
            d,p=self.read(actor="reader",device="phone")
            self.assertEqual(d.reason,"action_not_granted")
            self.assertIsNone(p)
            read.assert_not_called()
    def test_wrong_scope_and_device(self):
        for changes in (dict(account="other"),dict(collection="other"),dict(device="wrong")):
            d,p=self.read(**changes)
            self.assertFalse(d.allowed)
            self.assertIsNone(p)
    def test_stale_policy_and_expiry(self):
        for changes in (dict(policy_revision="2"),dict(now=100)):
            self.assertEqual(self.read(**changes)[1],None)
    def test_pending_revocation_denies(self):
        self.store.stage_revocation("a","c","3","member","device")
        self.assertEqual(self.read()[1],None)
    def test_committed_revocation_denies(self):
        self.store.revoke_grant("a","c","3","member","device")
        self.assertEqual(self.read(policy_revision="4")[0].reason,"revoked")
    def test_missing_revision(self):
        d,p=self.read(resource_revision="absent")
        self.assertEqual(d.reason,"revision_unavailable")
        self.assertIsNone(p)
        self.assertFalse(self.gate.suspended)
    def test_tampered_revision(self):
        with sqlite3.connect(self.path) as db:
            v=db.execute("SELECT payload FROM revisions").fetchone()[0]
            v=v[:-1]+bytes([v[-1]^1])
            db.execute("UPDATE revisions SET payload=?,digest=?",(v,hashlib.sha256(v).hexdigest()))
        self.assertIsNone(self.read()[1])
        self.assertTrue(self.gate.suspended)
    def test_invalid_request(self):
        self.assertEqual(self.read(now=True)[0].reason,"invalid_policy_request")
        self.assertIsNone(self.read(resource="")[1])
        self.assertTrue(self.read()[0].allowed)
