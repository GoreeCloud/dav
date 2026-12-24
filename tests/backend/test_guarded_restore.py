# SPDX-License-Identifier: GPL-3.0-or-later
"""Guarded restore against the installed backend. Synthetic data, no listener."""
from dataclasses import replace
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.dav_observation import capture_observed
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.family_spaces import FamilyPolicyStore
from services.dav_policy.guarded_restore import write_item
from services.dav_policy.guarded_restore import apply_observed_restore
from services.dav_policy.observation_history import record_observation, verify_observation_receipt  # noqa: F401
from services.dav_policy.observed_restore import preview_observed_restore
from services.dav_policy.policy_gate import FixturePolicyGate
from services.dav_policy.privacy import Grant
from services.dav_policy.recovery import RecoveryJournal, Revision  # noqa: F401
from services.dav_policy.write_fence import WriteFence
from services.dav_policy.engine import DavEngine

spec = importlib.util.spec_from_file_location(
    "guarded_restore_fixture", Path(__file__).with_name("test_installed_roundtrip.py"))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

SCOPE = dict(account="fixture", collection="calendar")
PATH = "/fixture/calendar/a.ics"
OTHER = "/fixture/calendar/b.ics"


def event(uid, summary):
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\n"
            f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20261215T000000Z\r\n"
            "DTSTART:20270115T100000Z\r\nDTEND:20270115T110000Z\r\n"
            f"SUMMARY:{summary}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


class GuardedRestoreTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.InstalledRoundTrip()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.journal = RecoveryJournal(
            Path(temp.name) / "history.sqlite",
            codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256)))
        self.fence = self.f.app = WriteFence(DavEngine(self.f.cfg), self.journal)
        self.addCleanup(self.fence.close)
        self.store = FamilyPolicyStore(self.journal)
        self.store.create(**SCOPE)
        self.gate = FixturePolicyGate(self.store)
        self.policy = "1"
        self.sent = []
        self.f.request("MKCALENDAR", "/fixture/calendar/", expected=201)
        self.f.request("PUT", PATH, event("a", "Original"), expected=201, mime="text/calendar")
        self.f.request("PUT", OTHER, event("b", "Untouched"), expected=201, mime="text/calendar")
        self.old = self.capture()
        self.receipt = record_observation(self.journal, self.old, **SCOPE)
        self.change("Changed")

    def request(self, method, path, *args, **kwargs):
        self.sent.append(method)
        return self.f.request(method, path, *args, **kwargs)

    def capture(self):
        return capture_observed(self.f.request, **SCOPE)

    def change(self, summary):
        self.f.request("PUT", PATH, event("a", summary), expected=204, mime="text/calendar")

    def body(self, path=PATH):
        return self.f.request("GET", path, expected=200)[1]

    def grant(self, *actions, actor="parent", expires=1000):
        self.policy = self.store.add_grant(
            "fixture", "calendar", self.policy,
            Grant(actor, "phone", frozenset(actions), expires)).revision

    def preview(self, receipt=None):
        return preview_observed_restore(self.journal, self.capture(), resource="a.ics",
                                        receipt_id=receipt or self.receipt, **SCOPE)

    def apply(self, preview=None, request=None, **changes):
        args = dict(policy_revision=self.policy, actor="parent", device="phone", now=10)
        return apply_observed_restore(self.gate, request or self.request,
                                      preview or self.preview(), **(args | changes))

    def assertNoWrite(self, result, status="refused"):
        self.assertEqual(result.status, status)
        self.assertFalse(result.write_sent)
        self.assertNotIn("PUT", self.sent)
        self.assertNotIn("DELETE", self.sent)

    def test_restores_exact_bytes_and_leaves_others_alone(self):
        self.grant("write", "recover")
        other = self.body(OTHER)
        result = self.apply()
        self.assertEqual((result.status, result.write_sent), ("restored", True))
        self.assertEqual(self.body().encode(), self.old.revisions[0].payload)
        self.assertEqual(self.body(OTHER), other)
        self.assertEqual(self.sent.count("PUT"), 1)

    def test_undo_brings_back_the_replaced_version(self):
        self.grant("write", "recover")
        before = self.body()
        first = self.apply()
        second = self.apply(self.preview(first.safety_receipt_id))
        self.assertEqual(second.status, "restored")
        self.assertEqual(self.body(), before)

    def test_contact_restores(self):
        make = ('<D:mkcol xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav"><D:set><D:prop>'
                '<D:resourcetype><D:collection/><C:addressbook/></D:resourcetype></D:prop></D:set></D:mkcol>')
        card = "BEGIN:VCARD\r\nVERSION:3.0\r\nUID:c\r\nFN:{0}\r\nN:{0};;;;\r\nEND:VCARD\r\n"
        self.f.request("MKCOL", "/fixture/people/", make, expected=201)
        path, scope = "/fixture/people/c.vcf", dict(account="fixture", collection="people")
        self.f.request("PUT", path, card.format("First"), expected=201, mime="text/vcard")
        old = capture_observed(self.f.request, **scope)
        receipt = record_observation(self.journal, old, **scope)
        self.f.request("PUT", path, card.format("Second"), expected=204, mime="text/vcard")
        self.store.create(**scope)
        revision = self.store.add_grant("fixture", "people", "1", Grant(
            "parent", "phone", frozenset({"write", "recover"}), 1000)).revision
        preview = preview_observed_restore(
            self.journal, capture_observed(self.f.request, **scope),
            resource="c.vcf", receipt_id=receipt, **scope)
        self.assertEqual(self.apply(preview, policy_revision=revision).status, "restored")
        self.assertEqual(self.body(path).encode(), old.revisions[0].payload)

    def test_needs_both_permissions(self):
        for actor, action in (("reader", "recover"), ("writer", "write")):
            self.grant(action, actor=actor)
            before, self.sent = self.journal.usage(), []
            result = self.apply(actor=actor)
            self.assertNoWrite(result)
            self.assertEqual(result.reason, "action_not_granted")
            # Refused at the start: nothing was read, and nothing was stored.
            self.assertEqual((self.sent, self.journal.usage()), ([], before))
        self.assertIn("Changed", self.body())

    def test_unknown_expired_revoked_and_stale_policy(self):
        self.assertNoWrite(self.apply())
        self.grant("write", "recover")
        self.assertEqual(self.apply(now=1000).reason, "expired")
        self.assertEqual(self.apply(device="tablet").reason, "no_grant")
        self.assertEqual(self.apply(policy_revision="1").reason, "stale_policy")
        self.assertTrue(self.gate.revoke(expected_revision=self.policy, actor="parent",
                                         device="phone", **SCOPE))
        self.assertNoWrite(self.apply(policy_revision=self.store.current(**SCOPE).revision))

    def test_change_after_preview_is_refused(self):
        self.grant("write", "recover")
        preview = self.preview()
        self.change("Newer edit")
        result = self.apply(preview)
        self.assertNoWrite(result)
        self.assertEqual(result.reason, "preview_no_longer_valid")
        self.assertIn("Newer edit", self.body())

    def test_deleted_resource_is_not_recreated(self):
        self.grant("write", "recover")
        preview = self.preview()
        self.f.request("DELETE", PATH, expected=200)
        self.assertNoWrite(self.apply(preview))
        self.f.request("GET", PATH, expected=404)

    def test_altered_preview_is_refused(self):
        self.grant("write", "recover")
        self.assertNoWrite(self.apply(replace(self.preview(), target_size=1)))
        self.assertNoWrite(self.apply(replace(self.preview(), resource="b.ics")))

    def test_edit_that_races_the_write_survives(self):
        """Another device saves after every check has passed."""
        self.grant("write", "recover")

        def racing(method, path, *args, **kwargs):
            if method == "PUT":
                self.change("Edit from another device")
            return self.request(method, path, *args, **kwargs)
        result = self.apply(request=racing)
        self.assertEqual((result.status, result.write_sent), ("unconfirmed", True))
        self.assertIn("Edit from another device", self.body())

    def test_lost_answer_is_settled_by_reading(self):
        self.grant("write", "recover")

        def lost(method, path, *args, **kwargs):
            answer = self.request(method, path, *args, **kwargs)
            if method == "PUT":
                raise ConnectionError("no answer")
            return answer
        self.assertEqual(self.apply(request=lost).status, "restored")

    def test_write_that_never_arrives(self):
        self.grant("write", "recover")

        def dropped(method, path, *args, **kwargs):
            if method == "PUT":
                raise ConnectionError("not sent")
            return self.request(method, path, *args, **kwargs)
        self.assertEqual(self.apply(request=dropped).status, "not_applied")
        self.assertIn("Changed", self.body())

    def test_unreadable_afterwards_is_not_called_restored(self):
        self.grant("write", "recover")
        done = []

        def silent(method, path, *args, **kwargs):
            if done:
                raise ConnectionError("no answer")
            answer = self.request(method, path, *args, **kwargs)
            if method == "PUT":
                done.append(True)
            return answer
        self.assertEqual(self.apply(request=silent).status, "unconfirmed")

    def test_no_write_when_current_version_cannot_be_kept(self):
        self.grant("write", "recover")
        preview = self.preview()
        self.journal.max_stored_bytes = self.journal.usage()["stored_payload_bytes"]
        result = self.apply(preview)
        self.assertNoWrite(result)
        self.assertEqual(result.reason, "current_version_not_preserved")

    def test_revoked_while_preserving(self):
        self.grant("write", "recover")
        preview = self.preview()

        def keep_then_revoke(*args, **kwargs):
            receipt = record_observation(*args, **kwargs)
            self.assertTrue(self.gate.revoke(expected_revision=self.policy, actor="parent",
                                             device="phone", **SCOPE))
            return receipt
        with patch("services.dav_policy.guarded_restore.record_observation", keep_then_revoke):
            result = self.apply(preview)
        self.assertNoWrite(result)
        self.assertIsNotNone(result.safety_receipt_id)
        self.assertIn("Changed", self.body())

    def test_already_current(self):
        self.grant("write", "recover")
        now = record_observation(self.journal, self.capture(), **SCOPE)
        self.assertNoWrite(self.apply(self.preview(now)), "already_current")

    def test_result_holds_no_contents(self):
        self.grant("write", "recover")
        self.assertNotIn("Original", repr(self.apply()))

    def test_rejects_wrong_objects_and_types(self):
        with self.assertRaises(ValueError):
            apply_observed_restore(None, self.request, self.preview(), policy_revision="1",
                                   actor="parent", device="phone", now=1)
        with self.assertRaises(ValueError):
            self.apply("not a preview")
        result = self.apply(replace(self.preview(), resource="a.txt"))
        self.assertNoWrite(result)
        self.assertEqual(result.reason, "unsupported_resource_type")

    def write(self, before, actor="parent"):
        return write_item(self.gate, self.request, resource="a.ics", before=before,
                          target=self.old.revisions[0].revision, safety_receipt_id=self.receipt,
                          policy_revision=self.policy, actor=actor, device="phone", now=10, **SCOPE)

    def current(self):
        return {r.resource: r.revision for r in self.capture().revisions}["a.ics"]

    def test_single_write_needs_permission(self):
        self.grant("write", "recover")
        self.assertEqual(self.write(self.current(), actor="stranger").reason, "no_grant")
        self.assertEqual(self.sent, [])

    def test_single_write_looks_at_the_item_first(self):
        self.grant("write", "recover")
        old = self.current()
        record_observation(self.journal, self.capture(), **SCOPE)
        self.change("Edited meanwhile")
        result = self.write(old)
        self.assertNoWrite(result)
        self.assertEqual(result.reason, "item_changed_after_preview")

    def test_single_write_needs_the_replaced_version_in_the_history(self):
        self.grant("write", "recover")
        result = self.write(self.current())
        self.assertNoWrite(result)
        self.assertEqual(result.reason, "current_version_not_preserved")


if __name__ == "__main__":
    unittest.main()
