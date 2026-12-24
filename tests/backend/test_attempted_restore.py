# SPDX-License-Identifier: GPL-3.0-or-later
"""The lasting note of a restore, with a process that really stops midway."""
from dataclasses import replace
import importlib.util
import os
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "attempted_restore_base", Path(__file__).with_name("test_guarded_restore.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from services.dav_policy import restore_attempts  # noqa: E402 (path set by base)
from services.dav_policy.guarded_restore import (  # noqa: E402
    apply_deleted_restore, preview_deleted_restore, settle_attempt)

PATH, SCOPE = base.PATH, base.SCOPE


class AttemptTests(unittest.TestCase):
    capture = base.GuardedRestoreTests.capture
    change = base.GuardedRestoreTests.change
    body = base.GuardedRestoreTests.body
    request = base.GuardedRestoreTests.request
    grant = base.GuardedRestoreTests.grant
    preview = base.GuardedRestoreTests.preview
    apply = base.GuardedRestoreTests.apply
    assertNoWrite = base.GuardedRestoreTests.assertNoWrite

    def setUp(self):
        base.GuardedRestoreTests.setUp(self)
        self.grant("write", "recover")

    def open(self):
        return restore_attempts.open_attempts(self.journal, **SCOPE)

    def settle(self, attempt, request=None, **changes):
        args = dict(policy_revision=self.policy, actor="parent", device="phone", now=20)
        return settle_attempt(self.gate, request or self.request, attempt, **(args | changes))

    def outcome(self, attempt_id):
        return restore_attempts.outcome(self.journal, attempt_id=attempt_id, **SCOPE)

    def stop_during_put(self, *, after, apply=None):
        """Run a restore in another process that dies at the PUT, like a crash."""
        def request(method, path, *args, **kwargs):
            if method == "PUT" and not after:
                os._exit(9)
            answer = self.f.request(method, path, *args, **kwargs)
            if method == "PUT":
                os._exit(9)
            return answer
        child = os.fork()
        if not child:
            try:
                # The server lives in the process that stops.
                self.f.app = base.WriteFence(self.fence._app, self.journal)
                (apply or self.apply)(request=request)
            finally:
                os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9)

    def silent_after_put(self):
        done = []

        def request(method, path, *args, **kwargs):
            if done:
                raise ConnectionError("no answer")
            answer = self.request(method, path, *args, **kwargs)
            if method == "PUT":
                done.append(True)
            return answer
        return request

    def test_finished_restore_leaves_nothing_open(self):
        result = self.apply()
        self.assertEqual((result.status, result.attempt_open, self.open()), ("restored", False, ()))
        self.assertEqual(self.outcome(result.attempt_id), "restored")

    def test_note_is_stored_before_the_write(self):
        seen = []

        def request(method, path, *args, **kwargs):
            if method == "PUT":
                seen.extend(self.open())
            return self.request(method, path, *args, **kwargs)
        self.apply(request=request)
        self.assertEqual([a.resource for a in seen], ["a.ics"])

    def test_crash_before_the_write(self):
        self.stop_during_put(after=False)
        attempt, = self.open()
        self.assertEqual((attempt.resource, attempt.target_revision),
                         ("a.ics", self.old.revisions[0].revision))
        result = self.settle(attempt)
        self.assertEqual((result.status, result.write_sent, result.attempt_open), ("not_applied", False, False))
        self.assertIn("Changed", self.body())
        self.assertEqual(self.open(), ())

    def test_crash_after_the_write(self):
        before = self.body()
        self.stop_during_put(after=True)
        attempt, = self.open()
        self.sent.clear()
        result = self.settle(attempt)
        self.assertEqual(result.status, "restored")
        self.assertEqual(set(self.sent), {"GET"})
        # The version from before the crash can still be brought back.
        self.assertEqual(self.apply(self.preview(result.safety_receipt_id)).status, "restored")
        self.assertEqual(self.body(), before)

    def test_crash_while_bringing_back_a_deleted_item(self):
        self.f.request("DELETE", PATH, expected=200)

        def apply(request):
            preview = preview_deleted_restore(self.journal, self.f.request, self.capture(),
                                              resource="a.ics", receipt_id=self.receipt, **SCOPE)
            return apply_deleted_restore(self.gate, request, preview, policy_revision=self.policy,
                                         actor="parent", device="phone", now=10)
        self.stop_during_put(after=False, apply=apply)
        attempt, = self.open()
        self.assertEqual((attempt.before, self.settle(attempt).status), ("absent", "not_applied"))
        self.stop_during_put(after=True, apply=apply)
        attempt, = self.open()
        self.assertEqual(self.settle(attempt).status, "restored")

    def test_open_attempt_blocks_only_that_item(self):
        self.stop_during_put(after=False)
        result = self.apply()
        self.assertNoWrite(result)
        self.assertEqual(result.reason, "earlier_attempt_unsettled")
        self.f.request("PUT", base.OTHER, base.event("b", "Edited"), expected=204, mime="text/calendar")
        other = base.preview_observed_restore(self.journal, self.capture(), resource="b.ics",
                                              receipt_id=self.receipt, **SCOPE)
        self.assertEqual(self.apply(other).status, "restored")
        self.settle(self.open()[0])
        self.assertEqual(self.apply().status, "restored")

    def test_unreadable_item_keeps_the_note_open(self):
        result = self.apply(request=self.silent_after_put())
        self.assertEqual((result.status, result.attempt_open), ("unconfirmed", True))
        attempt, = self.open()
        self.assertEqual(attempt.attempt_id, result.attempt_id)

        def silent(*args, **kwargs):
            raise ConnectionError("no answer")
        self.assertTrue(self.settle(attempt, request=silent).attempt_open)
        self.assertEqual(len(self.open()), 1)
        self.assertEqual(self.settle(attempt).status, "restored")

    def test_later_edit_is_reported_as_different(self):
        self.stop_during_put(after=True)
        self.change("Edited after the crash")
        attempt, = self.open()
        result = self.settle(attempt)
        self.assertEqual((result.status, result.attempt_open), ("unconfirmed", False))
        self.assertEqual(self.outcome(attempt.attempt_id), "differs")
        self.assertIn("Edited after the crash", self.body())

    def test_settling_needs_permission(self):
        self.grant("write", actor="writer")
        self.stop_during_put(after=False)
        attempt, = self.open()
        self.sent.clear()
        for who in (dict(actor="writer"), dict(actor="stranger"), dict(now=1000)):
            result = self.settle(attempt, **who)
            self.assertEqual((result.status, result.attempt_open), ("refused", True))
        self.assertEqual((self.sent, len(self.open())), ([], 1))

    def test_an_attempt_is_settled_once_and_cannot_be_altered(self):
        self.stop_during_put(after=False)
        attempt, = self.open()
        with self.assertRaises(ValueError):
            self.settle(replace(attempt, resource="b.ics"))
        self.settle(attempt)
        with self.assertRaises(ValueError):
            self.settle(attempt)
        with self.assertRaises(ValueError):
            restore_attempts.finish(self.journal, attempt, "restored")

    def test_no_note_no_write(self):
        with patch("services.dav_policy.restore_attempts._insert", side_effect=sqlite3.OperationalError):
            result = self.apply()
        self.assertNoWrite(result)
        self.assertEqual((result.reason, self.open()), ("attempt_not_recorded", ()))

    def test_note_that_cannot_be_closed_stays_open(self):
        with patch("services.dav_policy.restore_attempts.finish", side_effect=sqlite3.OperationalError):
            result = self.apply()
        self.assertEqual((result.status, result.attempt_open), ("restored", True))
        self.assertEqual(self.settle(self.open()[0]).status, "restored")

    def test_full_journal_can_still_close_a_note(self):
        self.stop_during_put(after=False)
        self.journal.max_stored_bytes = self.journal.usage()["stored_payload_bytes"]
        self.assertFalse(self.settle(self.open()[0]).attempt_open)

    def test_permission_withdrawn_after_the_note(self):
        real = restore_attempts.start

        def start_then_revoke(*args, **kwargs):
            attempt = real(*args, **kwargs)
            self.assertTrue(self.gate.revoke(expected_revision=self.policy, actor="parent",
                                             device="phone", **SCOPE))
            return attempt
        with patch("services.dav_policy.restore_attempts.start", start_then_revoke):
            result = self.apply()
        self.assertNoWrite(result)
        self.assertEqual((self.outcome(result.attempt_id), self.open()), ("not_sent", ()))

    def test_note_is_encrypted_and_tampering_is_noticed(self):
        self.stop_during_put(after=False)
        with sqlite3.connect(self.journal.path) as db:
            stored, = db.execute("SELECT payload FROM restore_attempts").fetchone()
            self.assertNotIn(b"a.ics", stored)
            db.execute("UPDATE restore_attempts SET collection='other'")
            db.execute("UPDATE restore_open SET collection='other'")
        with self.assertRaises(ValueError):
            restore_attempts.open_attempts(self.journal, account="fixture", collection="other")


if __name__ == "__main__":
    unittest.main()
