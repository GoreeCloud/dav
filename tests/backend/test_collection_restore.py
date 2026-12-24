# SPDX-License-Identifier: GPL-3.0-or-later
"""Restoring and undoing a whole collection, against the installed backend.

The collection starts with a, b, c and d. Then a and b are changed, c is
deleted and "new" is added. The restore must bring back a, b and c, leave d
alone and keep "new".
"""
from dataclasses import replace
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "collection_restore_base", Path(__file__).with_name("test_guarded_restore.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from services.dav_policy import restore_attempts  # noqa: E402 (path set by base)
from services.dav_policy.collection_restore import (  # noqa: E402
    apply_collection, preview_collection_restore, preview_collection_undo)
from services.dav_policy.guarded_restore import settle_attempt, write_item  # noqa: E402

SCOPE, event = base.SCOPE, base.event


class CollectionTests(unittest.TestCase):
    capture = base.GuardedRestoreTests.capture
    request = base.GuardedRestoreTests.request
    grant = base.GuardedRestoreTests.grant

    def setUp(self):
        self.f = base.fixture.InstalledRoundTrip()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.journal = base.RecoveryJournal(
            Path(temp.name) / "history.sqlite",
            codec=base.FixturePayloadCodec(base.AESGCM.generate_key(bit_length=256)))
        self.fence = self.f.app = base.WriteFence(self.f.app, self.journal)
        self.addCleanup(self.fence.close)
        self.store = base.FamilyPolicyStore(self.journal)
        self.store.create(**SCOPE)
        self.gate = base.FixturePolicyGate(self.store)
        self.policy, self.sent = "1", []
        self.grant("write", "recover", "delete")
        self.f.request("MKCALENDAR", "/fixture/calendar/", expected=201)
        for name in "abcd":
            self.put(name, "Original")
        self.receipt = base.record_observation(self.journal, self.capture(), **SCOPE)
        self.original = self.contents()
        self.put("a", "Changed", 204)
        self.put("b", "Changed", 204)
        self.delete("c")
        self.put("new", "Added later")
        self.broken = self.contents()

    def path(self, name):
        return f"/fixture/calendar/{name}.ics"

    def put(self, name, summary, expected=201):
        self.f.request("PUT", self.path(name), event(name, summary), expected=expected, mime="text/calendar")

    def delete(self, name):
        self.f.request("DELETE", self.path(name), expected=200)

    def contents(self):
        return {r.resource[:-4]: r.payload for r in self.capture().revisions}

    def preview(self, **changes):
        return preview_collection_restore(self.journal, self.f.request, self.capture(),
                                          **(dict(receipt_id=self.receipt, **SCOPE) | changes))

    def preview_undo(self, run_id, **changes):
        return preview_collection_undo(self.journal, self.f.request, self.capture(),
                                       **(dict(run_id=run_id, **SCOPE) | changes))

    def apply(self, preview=None, request=None, **changes):
        args = dict(policy_revision=self.policy, actor="parent", device="phone", now=10)
        return apply_collection(self.gate, request or self.request,
                                preview or self.preview(), **(args | changes))

    def open(self):
        return restore_attempts.open_attempts(self.journal, **SCOPE)

    def settle(self, attempt):
        return settle_attempt(self.gate, self.f.request, attempt, policy_revision=self.policy,
                              actor="parent", device="phone", now=20)

    def before_write(self, number, action):
        """A transport that calls action just before the given write."""
        writes = []

        def request(method, path, *args, **kwargs):
            if method in ("PUT", "DELETE"):
                writes.append(path)
                if len(writes) == number:
                    action()
            return self.request(method, path, *args, **kwargs)
        return request

    def assertNothingWritten(self, result, reason):
        self.assertEqual((result.status, result.reason), ("refused", reason))
        self.assertFalse({"PUT", "DELETE"} & set(self.sent))

    def test_preview_lists_every_change_and_writes_nothing(self):
        preview = self.preview()
        self.assertEqual([(s.action, s.resource) for s in preview.steps],
                         [("change", "a.ics"), ("change", "b.ics"), ("bring_back", "c.ics")])
        self.assertEqual(preview.unchanged, ("d.ics",))
        self.assertEqual(preview.kept, (("new.ics", "added_later"),))
        self.assertEqual(self.contents(), self.broken)

    def test_restore_then_undo_then_undo_that(self):
        first = self.apply()
        self.assertEqual((first.status, first.done), ("restored", ("a.ics", "b.ics", "c.ics")))
        restored = self.original | {"new": self.broken["new"]}
        self.assertEqual(self.contents(), restored)
        self.assertEqual(self.open(), ())
        undo = self.preview_undo(first.run_id)
        self.assertEqual([s.action for s in undo.steps], ["change", "change", "remove"])
        second = self.apply(undo)
        self.assertEqual(second.status, "restored")
        self.assertEqual(self.contents(), self.broken)
        third = self.apply(self.preview_undo(second.run_id))
        self.assertEqual(third.status, "restored")
        self.assertEqual(self.contents(), restored)

    def test_nothing_to_do(self):
        self.apply()
        self.sent.clear()
        self.assertEqual(self.apply().status, "nothing_to_do")
        self.assertFalse({"PUT", "DELETE"} & set(self.sent))

    def test_named_items_are_left_alone(self):
        result = self.apply(self.preview(leave=["b.ics"]))
        self.assertEqual(result.done, ("a.ics", "c.ics"))
        self.assertEqual(self.contents()["b"], self.broken["b"])

    def test_edit_between_preview_and_start(self):
        preview = self.preview()
        self.put("d", "New edit", 204)
        self.assertNothingWritten(self.apply(preview), "preview_no_longer_valid")

    def test_altered_preview(self):
        preview = self.preview()
        for altered in (replace(preview, steps=preview.steps[:1]), replace(preview, leave=("a.ics",))):
            self.assertNothingWritten(self.apply(altered), "preview_no_longer_valid")

    def test_edit_of_a_later_item_stops_the_run_and_survives(self):
        result = self.apply(request=self.before_write(1, lambda: self.put("b", "Edited meanwhile", 204)))
        self.assertEqual((result.status, result.done, result.stopped_at, result.not_started),
                         ("stopped", ("a.ics",), "b.ics", ("c.ics",)))
        self.assertIn(b"Edited meanwhile", self.contents()["b"])
        self.assertNotIn("c", self.contents())
        self.assertEqual(self.open(), ())
        # The finished part can be undone, and the edit still stays.
        self.assertEqual(self.apply(self.preview_undo(result.run_id)).done, ("a.ics",))
        self.assertEqual(self.contents()["a"], self.broken["a"])
        self.assertIn(b"Edited meanwhile", self.contents()["b"])

    def test_edit_in_the_moment_of_writing_survives(self):
        result = self.apply(request=self.before_write(2, lambda: self.put("b", "Edited meanwhile", 204)))
        self.assertEqual((result.status, result.stopped_at), ("stopped", "b.ics"))
        self.assertIn(b"Edited meanwhile", self.contents()["b"])

    def test_rest_can_be_restored_after_a_stop(self):
        self.apply(request=self.before_write(1, lambda: self.put("b", "Edited meanwhile", 204)))
        self.assertEqual(self.apply().done, ("b.ics", "c.ics"))
        self.assertEqual(self.contents(), self.original | {"new": self.broken["new"]})

    def test_moved_event_stops_and_can_be_left(self):
        self.f.request("PUT", self.path("moved"), event("c", "Moved"), expected=201, mime="text/calendar")
        result = self.apply()
        self.assertEqual((result.status, result.stopped_at), ("stopped", "c.ics"))
        self.assertEqual(self.apply(self.preview(leave=["c.ics"])).status, "nothing_to_do")

    def test_undo_keeps_what_changed_later(self):
        result = self.apply()
        self.put("a", "Edited after the restore", 204)
        self.put("c", "Edited after the restore", 204)
        undo = self.preview_undo(result.run_id)
        self.assertEqual(undo.kept, (("a.ics", "changed_later"), ("c.ics", "changed_later")))
        self.assertEqual(self.apply(undo).done, ("b.ics",))
        self.assertIn(b"after the restore", self.contents()["c"])

    def test_undo_never_removes_an_edited_item(self):
        """The edit arrives in the moment of the removal."""
        run = self.apply().run_id
        undo = self.preview_undo(run, leave=["a.ics", "b.ics"])
        result = self.apply(undo, request=self.before_write(1, lambda: self.put("c", "Edited", 204)))
        self.assertEqual((result.status, result.stopped_at), ("stopped", "c.ics"))
        self.assertIn(b"Edited", self.contents()["c"])

    def test_undo_never_removes_items_that_dav_did_not_bring_back(self):
        undo = self.preview_undo(self.apply().run_id)
        self.assertEqual([s.resource for s in undo.steps if s.action == "remove"], ["c.ics"])

    def test_every_permission_is_checked_before_the_first_write(self):
        self.grant("write", actor="writer")
        self.grant("recover", actor="reader")
        self.grant("write", "recover", actor="helper")
        preview = self.preview()
        for actor in ("writer", "reader"):
            self.assertNothingWritten(self.apply(preview, actor=actor), "action_not_granted")
        self.assertNothingWritten(self.apply(preview, actor="stranger"), "no_grant")
        run = self.apply(preview, actor="helper").run_id
        self.sent.clear()
        self.assertNothingWritten(self.apply(self.preview_undo(run), actor="helper"), "action_not_granted")

    def test_permission_withdrawn_midway_stops(self):
        def revoke():
            self.assertTrue(self.gate.revoke(expected_revision=self.policy, actor="parent",
                                             device="phone", **SCOPE))
        result = self.apply(request=self.before_write(1, revoke))
        self.assertEqual((result.status, result.done, result.stopped_at), ("stopped", ("a.ics",), "b.ics"))
        self.assertEqual(self.contents()["b"], self.broken["b"])

    def test_unconfirmed_deletion_fails_the_preview(self):
        def request(method, path, *args, **kwargs):
            if path == self.path("c"):
                raise ConnectionError("no answer")
            return self.f.request(method, path, *args, **kwargs)
        with self.assertRaises(ValueError):
            preview_collection_restore(self.journal, request, self.capture(), receipt_id=self.receipt, **SCOPE)

    def test_crash_in_the_middle(self):
        child = os.fork()
        if not child:
            try:
                # The server lives in the process that stops.
                self.f.app = base.WriteFence(self.fence._app, self.journal)
                self.apply(request=self.before_write(2, lambda: os._exit(9)))
            finally:
                os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9)
        run, = (a for a in self.open() if a.resource == "*")
        item, = (a for a in self.open() if a.resource != "*")
        self.assertEqual((item.resource, item.run_id), ("b.ics", run.attempt_id))
        # Nothing else can start, and the run cannot be closed before its item.
        self.assertNothingWritten(self.apply(), "earlier_attempt_unsettled")
        d = base.preview_observed_restore(self.journal, self.capture(), resource="a.ics",
                                          receipt_id=run.safety_receipt_id, **SCOPE)
        single = base.apply_observed_restore(self.gate, self.request, d, policy_revision=self.policy,
                                             actor="parent", device="phone", now=10)
        self.assertEqual(single.reason, "earlier_attempt_unsettled")
        self.assertEqual(self.settle(run).status, "refused")
        self.assertEqual(self.settle(item).status, "not_applied")
        self.assertEqual(self.settle(run).status, "stopped")
        self.assertEqual(self.open(), ())
        # Both ways out work: undo the finished part, then restore everything.
        self.assertEqual(self.apply(self.preview_undo(run.attempt_id)).done, ("a.ics",))
        self.assertEqual(self.contents(), self.broken)
        self.assertEqual(self.apply().done, ("a.ics", "b.ics", "c.ics"))

    def remove(self, actor):
        found = {r.resource: r.revision for r in self.capture().revisions}
        return write_item(self.gate, self.request, resource="d.ics", before=found["d.ics"],
                          target=restore_attempts.ABSENT, safety_receipt_id=self.receipt,
                          policy_revision=self.policy, actor=actor, device="phone", now=10, **SCOPE)

    def test_removal_needs_its_own_permission(self):
        self.grant("write", "recover", actor="helper")
        self.assertEqual(self.remove("helper").reason, "action_not_granted")
        self.assertEqual(self.sent, [])

    def test_permission_withdrawn_just_before_a_removal(self):
        real = restore_attempts.start

        def start_then_revoke(*args, **kwargs):
            attempt = real(*args, **kwargs)
            self.assertTrue(self.gate.revoke(expected_revision=self.policy, actor="parent",
                                             device="phone", **SCOPE))
            return attempt
        with patch("services.dav_policy.restore_attempts.start", start_then_revoke):
            result = self.remove("parent")
        self.assertEqual((result.status, result.write_sent, self.open()), ("refused", False, ()))
        self.assertIn("d", self.contents())

    def write(self, name, before):
        target = {r["resource"]: r["revision"] for r in base.verify_observation_receipt(
            self.journal, receipt_id=self.receipt, **SCOPE)["resources"]}[name]
        return write_item(self.gate, self.request, resource=name, before=before, target=target,
                          safety_receipt_id=self.receipt, policy_revision=self.policy,
                          actor="parent", device="phone", now=10, **SCOPE)

    def test_single_write_looks_at_the_item_first(self):
        old = {r.resource: r.revision for r in self.capture().revisions}["a.ics"]
        base.record_observation(self.journal, self.capture(), **SCOPE)
        self.put("a", "Edited meanwhile", 204)
        self.assertNothingWritten(self.write("a.ics", old), "item_changed_after_preview")

    def test_single_write_needs_the_replaced_version_in_the_history(self):
        now = {r.resource: r.revision for r in self.capture().revisions}["a.ics"]
        self.assertNothingWritten(self.write("a.ics", now), "current_version_not_preserved")

    def test_undo_needs_a_real_run(self):
        with self.assertRaises(KeyError):
            self.preview_undo("0" * 32)
        single = restore_attempts.run_items(self.journal, run_id=self.apply().run_id, **SCOPE)[0][0]
        with self.assertRaises(KeyError):
            self.preview_undo(single.attempt_id)


if __name__ == "__main__":
    unittest.main()
