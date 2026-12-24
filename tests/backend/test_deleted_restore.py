# SPDX-License-Identifier: GPL-3.0-or-later
"""Bringing back a deleted item, against the installed backend. Synthetic data."""
from dataclasses import replace
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "deleted_restore_base", Path(__file__).with_name("test_guarded_restore.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from services.dav_policy.guarded_restore import (  # noqa: E402 (path set by base)
    apply_deleted_restore, preview_deleted_restore)

PATH, OTHER, SCOPE, event = base.PATH, base.OTHER, base.SCOPE, base.event


class DeletedRestoreTests(unittest.TestCase):
    capture = base.GuardedRestoreTests.capture
    change = base.GuardedRestoreTests.change
    body = base.GuardedRestoreTests.body
    request = base.GuardedRestoreTests.request
    assertNoWrite = base.GuardedRestoreTests.assertNoWrite
    grant = base.GuardedRestoreTests.grant

    def setUp(self):
        base.GuardedRestoreTests.setUp(self)
        self.f.request("DELETE", PATH, expected=200)

    def preview(self, **changes):
        args = dict(resource="a.ics", receipt_id=self.receipt, **SCOPE)
        return preview_deleted_restore(self.journal, self.f.request, self.capture(), **(args | changes))

    def apply(self, preview=None, request=None, **changes):
        args = dict(policy_revision=self.policy, actor="parent", device="phone", now=10)
        return apply_deleted_restore(self.gate, request or self.request,
                                     preview or self.preview(), **(args | changes))

    def assertStillDeleted(self):
        self.f.request("GET", PATH, expected=404)

    def test_brings_back_exact_bytes_and_leaves_others_alone(self):
        self.grant("write", "recover")
        other = self.body(OTHER)
        result = self.apply()
        self.assertEqual((result.status, result.write_sent), ("restored", True))
        self.assertEqual(self.body().encode(), self.old.revisions[0].payload)
        self.assertEqual(self.body(OTHER), other)
        self.assertNotIn("DELETE", self.sent)

    def test_existing_item_cannot_be_previewed_as_deleted(self):
        with self.assertRaises(ValueError):
            self.preview(resource="b.ics")

    def test_missing_from_the_list_is_not_enough(self):
        """The server can leave an unreadable item out of a list."""
        hidden = replace(self.capture(), revisions=())
        with self.assertRaises(ValueError):
            preview_deleted_restore(self.journal, self.f.request, hidden,
                                    resource="b.ics", receipt_id=self.receipt, **SCOPE)

    def test_no_answer_is_not_deleted(self):
        def silent(*args, **kwargs):
            raise ConnectionError("no answer")
        with self.assertRaises(ValueError):
            preview_deleted_restore(self.journal, silent, self.capture(),
                                    resource="a.ics", receipt_id=self.receipt, **SCOPE)

    def test_never_seen_item_and_missing_receipt(self):
        with self.assertRaises(ValueError):
            self.preview(resource="never.ics")
        with self.assertRaises(KeyError):
            self.preview(receipt_id="0" * 64)

    def test_needs_both_permissions(self):
        for actor, action in (("reader", "recover"), ("writer", "write")):
            self.grant(action, actor=actor)
            preview, before, self.sent = self.preview(), self.journal.usage(), []
            result = self.apply(preview, actor=actor)
            self.assertNoWrite(result)
            self.assertEqual((self.sent, self.journal.usage()), ([], before))
        self.assertStillDeleted()

    def test_created_again_after_preview(self):
        self.grant("write", "recover")
        preview = self.preview()
        self.f.request("PUT", PATH, event("a", "Made again"), expected=201, mime="text/calendar")
        self.assertNoWrite(self.apply(preview))
        self.assertIn("Made again", self.body())

    def test_other_item_changed_after_preview(self):
        self.grant("write", "recover")
        preview = self.preview()
        self.f.request("DELETE", OTHER, expected=200)
        self.assertNoWrite(self.apply(preview))

    def test_altered_preview(self):
        self.grant("write", "recover")
        self.assertNoWrite(self.apply(replace(self.preview(), target_size=1)))
        self.assertStillDeleted()

    def test_item_created_while_writing_survives(self):
        self.grant("write", "recover")

        def racing(method, path, *args, **kwargs):
            if method == "PUT":
                self.f.request("PUT", PATH, event("a", "From another device"),
                               expected=201, mime="text/calendar")
            return self.request(method, path, *args, **kwargs)
        self.assertEqual(self.apply(request=racing).status, "unconfirmed")
        self.assertIn("From another device", self.body())

    def test_same_event_under_another_name_is_not_doubled(self):
        """The item was moved, not lost: the server refuses the same UID twice."""
        self.grant("write", "recover")
        self.f.request("PUT", "/fixture/calendar/moved.ics", event("a", "Moved"),
                       expected=201, mime="text/calendar")
        self.assertEqual(self.apply().status, "not_applied")
        self.assertStillDeleted()

    def test_lost_answer_and_lost_write(self):
        self.grant("write", "recover")

        def dropped(method, path, *args, **kwargs):
            if method == "PUT":
                raise ConnectionError("not sent")
            return self.request(method, path, *args, **kwargs)

        def lost(method, path, *args, **kwargs):
            answer = self.request(method, path, *args, **kwargs)
            if method == "PUT":
                raise ConnectionError("no answer")
            return answer
        self.assertEqual(self.apply(request=dropped).status, "not_applied")
        self.assertStillDeleted()
        self.assertEqual(self.apply(request=lost).status, "restored")

    def test_revoked_while_preserving(self):
        self.grant("write", "recover")
        preview, real = self.preview(), base.record_observation

        def keep_then_revoke(*args, **kwargs):
            receipt = real(*args, **kwargs)
            self.assertTrue(self.gate.revoke(expected_revision=self.policy, actor="parent",
                                             device="phone", **SCOPE))
            return receipt
        with patch("services.dav_policy.guarded_restore.record_observation", keep_then_revoke):
            self.assertNoWrite(self.apply(preview))
        self.assertStillDeleted()

    def test_nothing_comes_back_when_the_collection_cannot_be_kept(self):
        self.grant("write", "recover")
        preview = self.preview()
        self.journal.max_stored_bytes = self.journal.usage()["stored_payload_bytes"]
        result = self.apply(preview)
        self.assertNoWrite(result)
        self.assertEqual(result.reason, "current_version_not_preserved")

    def test_the_two_kinds_of_preview_do_not_mix(self):
        self.grant("write", "recover")
        preview = self.preview()
        with self.assertRaises(ValueError):
            base.apply_observed_restore(self.gate, self.request, preview, policy_revision=self.policy,
                                        actor="parent", device="phone", now=1)
        with self.assertRaises(ValueError):
            self.apply("not a preview")


if __name__ == "__main__":
    unittest.main()
