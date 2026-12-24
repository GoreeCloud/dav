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
from services.dav_policy.portability import verify_export, MAX_EXPORT_RESOURCES
from services.dav_policy.privacy import Grant

class GuardedExportTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"fixture.sqlite"
        self.j=RecoveryJournal(self.path,codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256)))
        self.store=FamilyPolicyStore(self.j)
        self.store.create("a","c")
        self.store.add_grant("a","c","1",Grant("exporter","device",frozenset({"export"}),100))
        self.store.add_grant("a","c","2",Grant("reader","phone",frozenset({"read","recover"}),100))
        self.j.record("a","c",[Revision("contact","r1",b"contact"),Revision("event","r2",b"event")])
        self.gate=FixturePolicyGate(self.store)
        self.doc=dict(account="a",collection="c",generation="g",complete=True,
                      resources={"contact":"r1","event":"r2"})
        self.req=dict(document=self.doc,policy_revision="3",actor="exporter",device="device",now=1)
    def export(self,**changes):
        return self.gate.export_collection(**(self.req|changes))
    def test_explicit_export(self):
        d,raw=self.export()
        self.assertTrue(d.allowed)
        self.assertEqual(verify_export(raw,self.doc).resource_count,2)
    def test_same_database_snapshot(self):
        with patch.object(self.store,"_current_in",wraps=self.store._current_in) as current, patch.object(self.j,"_recover_in",wraps=self.j._recover_in) as read:
            self.assertTrue(self.export()[0].allowed)
            self.assertEqual(read.call_count,2)
            for call in read.call_args_list:
                self.assertIs(current.call_args.args[0],call.args[0])
    def test_read_and_recover_insufficient(self):
        with patch.object(self.j,"_recover_in",wraps=self.j._recover_in) as read:
            d,raw=self.export(actor="reader",device="phone")
            self.assertEqual(d.reason,"action_not_granted")
            self.assertIsNone(raw)
            read.assert_not_called()
    def test_wrong_scope_and_device(self):
        for changes in (dict(document={**self.doc,"account":"other"}),dict(document={**self.doc,"collection":"other"}),dict(device="wrong")):
            d,raw=self.export(**changes)
            self.assertFalse(d.allowed)
            self.assertIsNone(raw)
    def test_stale_and_expired(self):
        for changes in (dict(policy_revision="2"),dict(now=100)):
            self.assertIsNone(self.export(**changes)[1])
    def test_pending_revocation(self):
        self.store.stage_revocation("a","c","3","exporter","device")
        self.assertIsNone(self.export()[1])
        self.assertIsNone(FixturePolicyGate(self.store).export_collection(**self.req)[1])
    def test_committed_revocation(self):
        self.store.revoke_grant("a","c","3","exporter","device")
        d,raw=self.export(policy_revision="4")
        self.assertEqual(d.reason,"revoked")
        self.assertIsNone(raw)
    def test_missing_second_revision_returns_no_archive(self):
        d,raw=self.export(document={**self.doc,"resources":{"contact":"r1","event":"missing"}})
        self.assertEqual(d.reason,"revision_unavailable")
        self.assertIsNone(raw)
        self.assertFalse(self.gate.suspended)
    def test_corrupt_revision_suspends(self):
        with sqlite3.connect(self.path) as db:
            v=db.execute("SELECT payload FROM revisions WHERE resource='event'").fetchone()[0]
            v=v[:-1]+bytes([v[-1]^1])
            db.execute("UPDATE revisions SET payload=?,digest=? WHERE resource='event'",(v,hashlib.sha256(v).hexdigest()))
        self.assertIsNone(self.export()[1])
        self.assertTrue(self.gate.suspended)
        self.assertEqual(self.export()[0].reason,"policy_gate_suspended")
    def test_invalid_requests_do_not_suspend(self):
        for changes in (dict(now=True),dict(actor=""),dict(document={**self.doc,"complete":False}),dict(document={**self.doc,"resources":{str(i):"r" for i in range(MAX_EXPORT_RESOURCES+1)}})):
            self.assertEqual(self.export(**changes)[0].reason,"invalid_policy_request")
        self.assertFalse(self.gate.suspended)
        self.assertTrue(self.export()[0].allowed)
    def test_empty_export_still_needs_grant(self):
        doc={**self.doc,"resources":{}}
        self.assertIsNone(self.export(document=doc,actor="reader",device="phone")[1])
        self.assertEqual(verify_export(self.export(document=doc)[1],doc).resource_count,0)
    def test_no_journal_mutation(self):
        before=self.j.usage()
        self.assertTrue(self.export()[0].allowed)
        self.assertEqual(self.j.usage(),before)
