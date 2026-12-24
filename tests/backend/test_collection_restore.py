# SPDX-License-Identifier: GPL-3.0-or-later
"""Restoring and undoing a whole collection, against the installed backend.

The collection starts with a, b, c and d. Then a and b are changed, c is
deleted and "new" is added. The restore must bring back a, b and c, leave d
alone and keep "new".
"""
from dataclasses import replace
import fcntl
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from radicale import pathutils

spec = importlib.util.spec_from_file_location(
    "collection_restore_base", Path(__file__).with_name("test_guarded_restore.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from services.dav_policy import restore_attempts  # noqa: E402 (path set by base)
from services.dav_policy.collection_restore import (  # noqa: E402
    _uids, apply_collection, preview_collection_restore, preview_collection_undo)
from services.dav_policy.dav_observation import _LIST_REQUEST, parse_listing  # noqa: E402
from services.dav_policy.guarded_restore import (  # noqa: E402
    apply_deleted_restore, preview_deleted_restore, settle_attempt)
from services.dav_policy.write_fence import HEADER  # noqa: E402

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
        self.fence = self.f.app = base.WriteFence(base.DavEngine(self.f.cfg), self.journal)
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

    def at_write(self, before=None, after=None):
        """A transport that calls before or after around the one write."""
        def request(method, path, *args, **kwargs):
            if method == "POST" and before:
                before()
            answer = self.request(method, path, *args, **kwargs)
            if method == "POST" and after:
                after()
            return answer
        return request

    def assertNothingWritten(self, result, reason):
        self.assertEqual((result.status, result.reason), ("refused", reason))
        self.assertNotIn("POST", self.sent)

    def assertUntouched(self, result, reason="resource_unchanged"):
        self.assertEqual((result.status, result.reason, result.run_open), ("not_applied", reason, False))
        self.assertEqual(self.open(), ())

    def test_preview_lists_every_change_and_writes_nothing(self):
        preview = self.preview()
        self.assertEqual([(s.action, s.resource) for s in preview.steps],
                         [("change", "a.ics"), ("change", "b.ics"), ("bring_back", "c.ics")])
        self.assertEqual(preview.unchanged, ("d.ics",))
        self.assertEqual(preview.kept, (("new.ics", "added_later"),))
        self.assertEqual(self.contents(), self.broken)

    def test_restore_then_undo_then_undo_that(self):
        first = self.apply()
        self.assertEqual(first.status, "restored")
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
        self.assertNotIn("POST", self.sent)

    def test_named_items_are_left_alone(self):
        result = self.apply(self.preview(leave=["b.ics"]))
        self.assertEqual(result.status, "restored")
        self.assertEqual(self.contents(), self.original | {"b": self.broken["b"], "new": self.broken["new"]})

    def test_edit_between_preview_and_start(self):
        preview = self.preview()
        self.put("d", "New edit", 204)
        self.assertNothingWritten(self.apply(preview), "preview_no_longer_valid")

    def test_altered_preview(self):
        preview = self.preview()
        for altered in (replace(preview, steps=preview.steps[:1]), replace(preview, leave=("a.ics",))):
            self.assertNothingWritten(self.apply(altered), "preview_no_longer_valid")

    def test_edit_in_the_moment_of_writing_survives_and_nothing_is_restored(self):
        for name in ("b", "d"):
            result = self.apply(request=self.at_write(lambda: self.put(name, "Edited meanwhile", 204)))
            self.assertEqual(result.run_open, False)
            now = self.contents()
            self.assertIn(b"Edited meanwhile", now[name])
            self.assertEqual({k: v for k, v in now.items() if k not in "bd"},
                             {k: v for k, v in self.broken.items() if k not in "bd"})
        self.assertEqual(self.apply().status, "restored")

    def test_moved_event_is_not_copied(self):
        self.f.request("PUT", self.path("moved"), event("c", "Moved"), expected=201, mime="text/calendar")
        moved = self.contents()["moved"]
        preview = self.preview()
        self.assertIn(("c.ics", "present_under_another_name"), preview.kept)
        self.assertEqual(self.apply(preview).status, "restored")
        expected = self.original | {"new": self.broken["new"], "moved": moved}
        del expected["c"]
        self.assertEqual(self.contents(), expected)

    def test_server_refuses_the_same_event_twice(self):
        """Also when the preview did not notice."""
        self.f.request("PUT", self.path("moved"), event("c", "Moved"), expected=201, mime="text/calendar")
        before = self.contents()
        with patch("services.dav_policy.collection_restore._uids", return_value=set()):
            self.assertUntouched(self.apply())
        self.assertEqual(self.contents(), before)

    def test_undo_keeps_what_changed_later(self):
        result = self.apply()
        self.put("a", "Edited after the restore", 204)
        self.put("c", "Edited after the restore", 204)
        undo = self.preview_undo(result.run_id)
        self.assertEqual(undo.kept, (("a.ics", "changed_later"), ("c.ics", "changed_later")))
        self.assertEqual([step.resource for step in undo.steps], ["b.ics"])
        self.assertEqual(self.apply(undo).status, "restored")
        self.assertEqual(self.contents()["b"], self.broken["b"])
        self.assertIn(b"after the restore", self.contents()["c"])

    def test_undo_never_removes_an_edited_item(self):
        """The edit arrives in the moment of the removal."""
        run = self.apply().run_id
        undo = self.preview_undo(run, leave=["a.ics", "b.ics"])
        result = self.apply(undo, request=self.at_write(lambda: self.put("c", "Edited", 204)))
        self.assertEqual((result.status, result.reason), ("unconfirmed", "resource_differs"))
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

    def test_permission_withdrawn_after_the_note(self):
        real = restore_attempts.start

        def start_then_revoke(*args, **kwargs):
            attempt = real(*args, **kwargs)
            self.assertTrue(self.gate.revoke(expected_revision=self.policy, actor="parent",
                                             device="phone", **SCOPE))
            return attempt
        with patch("services.dav_policy.restore_attempts.start", start_then_revoke):
            self.assertNothingWritten(self.apply(), "stale_policy")
        self.assertEqual((self.contents(), self.open()), (self.broken, ()))

    def test_unconfirmed_deletion_fails_the_preview(self):
        def request(method, path, *args, **kwargs):
            if path == self.path("c"):
                raise ConnectionError("no answer")
            return self.f.request(method, path, *args, **kwargs)
        with self.assertRaises(ValueError):
            preview_collection_restore(self.journal, request, self.capture(), receipt_id=self.receipt, **SCOPE)

    def crash(self, action):
        """Run action in a process of its own that has the server and must stop."""
        child = os.fork()
        if not child:
            try:
                self.f.app = base.WriteFence(base.DavEngine(self.f.cfg), self.journal)
                action()
            finally:
                os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9)
        run, = self.open()
        return run

    def leftovers(self):
        return list((self.f.root / "store").rglob(".Radicale.tmp-*"))

    def test_crash_just_before_the_exchange(self):
        def action():
            with patch("radicale.pathutils.renameat2", lambda *args: os._exit(9)):
                self.apply()
        run = self.crash(action)
        self.assertEqual(self.contents(), self.broken)
        self.assertEqual(len(self.leftovers()), 1)
        # Nothing else can start until the run is settled.
        self.assertNothingWritten(self.apply(), "earlier_attempt_unsettled")
        single = base.preview_observed_restore(self.journal, self.capture(), resource="a.ics",
                                               receipt_id=self.receipt, **SCOPE)
        self.assertEqual(base.apply_observed_restore(
            self.gate, self.request, single, policy_revision=self.policy, actor="parent",
            device="phone", now=10).reason, "earlier_attempt_unsettled")
        self.assertEqual(self.settle(run).status, "not_applied")
        with self.assertRaises(ValueError):
            self.preview_undo(run.attempt_id)
        self.assertEqual(self.apply().status, "restored")
        self.assertEqual(self.leftovers(), [])

    def test_crash_just_after_the_exchange(self):
        def action():
            real = pathutils.renameat2

            def exchange(*args):
                real(*args)
                os._exit(9)
            with patch("radicale.pathutils.renameat2", exchange):
                self.apply()
        run = self.crash(action)
        self.assertEqual(self.settle(run).status, "restored")
        self.assertEqual(self.contents(), self.original | {"new": self.broken["new"]})
        self.assertEqual(self.apply(self.preview_undo(run.attempt_id)).status, "restored")
        self.assertEqual(self.contents(), self.broken)

    def test_lost_answer(self):
        def lost():
            raise ConnectionError("no answer")
        self.assertEqual(self.apply(request=self.at_write(after=lost)).status, "restored")

    def test_write_that_arrives_after_the_note_is_closed(self):
        late = []

        def slow(method, path, *args, **kwargs):
            if method == "POST":
                late.append((path, kwargs))
                raise ConnectionError("no answer in time")
            return self.request(method, path, *args, **kwargs)
        self.assertUntouched(self.apply(request=slow), "never_reached_the_server")
        (path, kwargs), = late
        self.f.request("POST", path, **(kwargs | {"expected": 412}))
        self.assertEqual(self.contents(), self.broken)

    def test_no_exchange_means_no_change(self):
        """For example on a file system that cannot do it."""
        answers = []
        with patch("radicale.pathutils.renameat2", lambda *args: -1):
            self.assertUntouched(self.apply(request=self.at_write(after=lambda: answers.append("done"))))
        self.assertEqual(answers, [])
        with patch("radicale.pathutils.renameat2", None):
            self.assertUntouched(self.apply())
        self.assertEqual((self.contents(), self.leftovers()), (self.broken, []))

    def test_other_devices_never_see_it_half_done(self):
        """Read the list all the time while restoring and undoing."""
        before = self.listing()
        seen, stop = [], threading.Event()

        def watch():
            while not stop.is_set():
                seen.append(self.listing())
        watcher = threading.Thread(target=watch)
        watcher.start()
        try:
            run = self.apply().run_id
            after = self.listing()
            for _ in range(4):
                run = self.apply(self.preview_undo(run)).run_id
        finally:
            stop.set()
            watcher.join()
        self.assertGreater(len(seen), 5)
        self.assertNotEqual(before, after)
        self.assertEqual([s for s in seen if s not in (before, after)], [])

    def listing(self):
        return parse_listing(self.f.request("PROPFIND", "/fixture/calendar/", _LIST_REQUEST,
                                            expected=207, HTTP_DEPTH="1")[1], "/fixture/calendar/")[1]

    def sync(self, token=""):
        """What a phone asks: everything that changed since the last time."""
        _, body = self.f.request("REPORT", "/fixture/calendar/", (
            '<D:sync-collection xmlns:D="DAV:"><D:sync-token>' + token + '</D:sync-token>'
            '<D:prop><D:getetag/></D:prop></D:sync-collection>'), expected=207)
        root = ElementTree.fromstring(body)
        return root.findtext("{DAV:}sync-token"), {
            r.findtext("{DAV:}href").rpartition("/")[2]: r.findtext("{DAV:}status") for r in root.findall("{DAV:}response")}

    def test_phones_learn_about_exactly_the_restored_items(self):
        token, _ = self.sync()
        run = self.apply().run_id
        token, changed = self.sync(token)
        self.assertEqual(changed.keys(), {"a.ics", "b.ics", "c.ics"})
        self.apply(self.preview_undo(run))
        _, changed = self.sync(token)
        self.assertEqual(changed.keys(), {"a.ics", "b.ics", "c.ics"})
        self.assertIn("404", changed["c.ics"])

    def test_name_and_color_of_the_calendar_stay(self):
        self.f.request("PROPPATCH", "/fixture/calendar/", (
            '<D:propertyupdate xmlns:D="DAV:"><D:set><D:prop><D:displayname>Made-up family</D:displayname>'
            '</D:prop></D:set></D:propertyupdate>'), expected=207)
        self.assertEqual(self.apply().status, "restored")
        self.assertIn("Made-up family", self.f.request(
            "PROPFIND", "/fixture/calendar/", '<D:propfind xmlns:D="DAV:"><D:prop><D:displayname/></D:prop></D:propfind>',
            expected=207)[1])

    def test_unreadable_file_under_the_same_name_is_not_replaced(self):
        """The server says that c is gone, although there is a file."""
        folder = next(p.parent for p in (self.f.root / "store").rglob("d.ics") if ".Radicale.cache" not in p.parts)
        file = folder / "c.ics"
        file.write_text("not a calendar")
        self.f.request("GET", self.path("c"), expected=404)
        self.assertUntouched(self.apply())
        single = preview_deleted_restore(self.journal, self.f.request, self.capture(), resource="c.ics",
                                              receipt_id=self.receipt, **SCOPE)
        result = apply_deleted_restore(self.gate, self.request, single, policy_revision=self.policy,
                                            actor="parent", device="phone", now=10)
        self.assertEqual(result.status, "not_applied")
        self.assertEqual(file.read_text(), "not a calendar")
        self.assertEqual(self.apply(self.preview(leave=["c.ics"])).status, "restored")
        self.assertEqual(file.read_text(), "not a calendar")

    def test_only_the_fence_can_ask_the_engine(self):
        preview = self.preview()
        generation = preview.observed_generation
        self.f.request("POST", "/fixture/calendar/", expected=405, HTTP_IF_MATCH=generation)
        self.f.request("POST", "/fixture/calendar/", expected=405, HTTP_IF_MATCH=generation,
                       HTTP_GOREECLOUD_RESTORE_PLAN="x")
        for changes in (dict(HTTP_IF_MATCH=None), dict(HTTP_IF_MATCH="*"), dict(path="/fixture/other/"),
                        dict(path=self.path("a")), dict(method="PUT"), dict(method="DELETE"), dict(body="x")):
            run = self.note(preview)
            sent = {"HTTP_IF_MATCH": generation, HEADER: run.attempt_id} | {
                k: v for k, v in changes.items() if k.startswith("HTTP")}
            self.f.request(changes.get("method", "POST"), changes.get("path", "/fixture/calendar/"),
                           changes.get("body", ""), expected=412,
                           **{k: v for k, v in sent.items() if v is not None})
            self.assertEqual(self.settle(run).status, "not_applied")
        self.assertEqual(self.contents(), self.broken)

    def note(self, preview):
        return restore_attempts.start(
            self.journal, resource="*", before=preview.observed_generation, target_revision=preview.source,
            safety_receipt_id=self.receipt, started_at=1,
            steps=tuple((s.resource, s.before, s.target) for s in preview.steps), **SCOPE)

    def test_engine_checks_its_own_rights(self):
        engine = self.fence._app
        with patch.object(engine._rights, "authorization", lambda *args: "r"):
            result = self.apply()
        self.assertUntouched(result)

    def test_server_without_a_fence_or_the_new_step(self):
        self.f.app = self.fence._app
        self.assertNothingWritten(self.apply(), "no_write_fence")
        self.fence._app = base.fixture.app.Application(self.f.cfg)
        self.f.app = self.fence
        self.assertUntouched(self.apply())

    def test_item_that_the_engine_would_store_differently(self):
        """Then the restored version would not be the one in the history."""
        text = event("odd", "Odd").replace("BEGIN:VEVENT", "begin:vevent").encode()
        odd = base.Revision("odd.ics", '"' + sha256(text).hexdigest() + '"', text)
        old = self.capture()
        receipt = base.record_observation(
            self.journal, replace(old, revisions=(*old.revisions, odd)), **SCOPE)
        preview = self.preview(receipt_id=receipt)
        self.assertEqual([(s.action, s.resource) for s in preview.steps], [("bring_back", "odd.ics")])
        self.assertUntouched(self.apply(preview))
        self.assertEqual(self.contents(), self.broken)

    def test_folder_of_another_running_restore_is_left_alone(self):
        root = next(p for p in (self.f.root / "store").rglob("calendar")).parent
        running, dead = root / ".Radicale.tmp-restore-one", root / ".Radicale.tmp-restore-two"
        running.mkdir(), dead.mkdir()
        fd = os.open(running, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.assertEqual(self.apply().status, "restored")
        self.assertEqual(self.leftovers(), [running])

    def test_full_history_refuses(self):
        preview = self.preview()
        self.journal.max_stored_bytes = self.journal.usage()["stored_payload_bytes"]
        self.assertNothingWritten(self.apply(preview), "current_version_not_preserved")

    def test_changed_only_later_is_settled_as_different(self):
        def edit_and_lose():
            self.put("a", "Edited after", 204)
            raise ConnectionError("no answer")
        result = self.apply(request=self.at_write(after=edit_and_lose))
        self.assertEqual((result.status, result.reason, result.run_open),
                         ("unconfirmed", "resource_differs", False))
        undo = self.preview_undo(result.run_id)
        self.assertEqual(undo.kept, (("a.ics", "changed_later"),))
        self.assertEqual(self.apply(undo).status, "restored")

    def test_alarm_uid_does_not_count(self):
        text = event("x", "Alarm").replace("END:VEVENT", "BEGIN:VALARM\r\nUID:alarm\r\nEND:VALARM\r\nEND:VEVENT")
        self.assertEqual(_uids(text), {"x"})
        self.assertEqual(_uids(text.replace("UID:x", "UID;X=1:long\r\n er")), {"longer"})
        self.assertEqual(_uids("BEGIN:VCARD\r\nUID:c\r\nEND:VCARD\r\n"), {"c"})

    def test_more_than_64_items(self):
        for i in range(70):
            self.put(f"many{i:02}", "Original")
        receipt = base.record_observation(self.journal, self.capture(), **SCOPE)
        wanted = self.contents()
        for i in range(70):
            self.delete(f"many{i:02}") if i % 2 else self.put(f"many{i:02}", "Changed", 204)
        self.assertEqual(self.apply(self.preview(receipt_id=receipt)).status, "restored")
        self.assertEqual(self.contents(), wanted)

    def test_undo_needs_a_real_run(self):
        with self.assertRaises(KeyError):
            self.preview_undo("0" * 32)
        single = base.preview_observed_restore(self.journal, self.capture(), resource="a.ics",
                                               receipt_id=self.receipt, **SCOPE)
        done = base.apply_observed_restore(self.gate, self.request, single, policy_revision=self.policy,
                                           actor="parent", device="phone", now=10)
        with self.assertRaises(KeyError):
            self.preview_undo(done.attempt_id)


if __name__ == "__main__":
    unittest.main()
