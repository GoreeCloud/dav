# SPDX-License-Identifier: GPL-3.0-or-later
"""Late, repeated and unfinished writes, against the installed backend."""
import importlib.util
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "fenced_restore_base", Path(__file__).with_name("test_attempted_restore.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
base = module.base

from services.dav_policy import restore_attempts, write_fence  # noqa: E402 (path set by base)

PATH, OTHER, SCOPE = base.PATH, base.OTHER, base.SCOPE


class FenceTests(unittest.TestCase):
    for name in ("capture", "change", "body", "request", "grant", "preview", "apply", "assertNoWrite",
                 "open", "settle", "outcome", "stop_during_put"):
        locals()[name] = getattr(module.AttemptTests, name)

    def setUp(self):
        module.AttemptTests.setUp(self)

    def start_note(self):
        """A note for the write that apply would send, without sending it."""
        current = {r.resource: r.revision for r in self.capture().revisions}["a.ics"]
        return restore_attempts.start(
            self.journal, resource="a.ics", before=current, target_revision=self.old.revisions[0].revision,
            safety_receipt_id=self.receipt, started_at=1, **SCOPE)

    def send(self, attempt, *, expected, path=PATH, method="PUT", text=None, **headers):
        text = self.old.revisions[0].payload.decode() if text is None else text
        sent = {"HTTP_IF_MATCH": attempt.before, write_fence.HEADER: attempt.attempt_id} | headers
        return self.f.request(method, path, text, expected=expected, mime="text/calendar",
                              **{k: v for k, v in sent.items() if v is not None})

    def test_write_that_arrives_after_the_note_is_closed(self):
        late = []

        def slow(method, path, *args, **kwargs):
            if method == "PUT":
                late.append((method, path, args, kwargs))
                raise ConnectionError("no answer in time")
            return self.request(method, path, *args, **kwargs)
        before = self.body()
        result = self.apply(request=slow)
        self.assertEqual((result.status, result.reason, result.attempt_open),
                         ("not_applied", "never_reached_the_server", False))
        (method, path, args, kwargs), = late
        self.f.request(method, path, *args, **(kwargs | {"expected": 412}))
        self.assertEqual(self.body(), before)
        self.assertEqual(self.outcome(result.attempt_id), "not_applied")

    def test_write_that_arrives_twice(self):
        """After an undo, a repeated copy of the first write must not count."""
        copies = []

        def repeating(method, path, *args, **kwargs):
            if method == "PUT":
                copies.append((method, path, args, kwargs))
            return self.request(method, path, *args, **kwargs)
        before = self.body()
        first = self.apply(request=repeating)
        self.apply(self.preview(first.safety_receipt_id))
        self.assertEqual(self.body(), before)
        (method, path, args, kwargs), = copies
        self.f.request(method, path, *args, **(kwargs | {"expected": 412}))
        self.assertEqual(self.body(), before)

    def test_write_that_the_server_is_still_working_on(self):
        reached, go_on = threading.Event(), threading.Event()
        engine = self.fence._app

        def slow_engine(environ, start_response):
            if environ["REQUEST_METHOD"] == "PUT":
                reached.set()
                go_on.wait(30)
            return engine(environ, start_response)
        self.fence._app = slow_engine
        attempt = self.start_note()
        server = threading.Thread(target=self.send, args=(attempt,), kwargs={"expected": 204})
        server.start()
        self.addCleanup(server.join)
        self.addCleanup(go_on.set)
        self.assertTrue(reached.wait(30))
        result = self.settle(attempt)
        self.assertEqual((result.status, result.reason, result.attempt_open),
                         ("unconfirmed", "still_writing", True))
        go_on.set()
        server.join()
        self.assertEqual(self.settle(attempt).status, "restored")

    def test_server_that_died_while_writing(self):
        for after, status in ((False, "not_applied"), (True, "restored")):
            self.change("Changed")
            attempt = self.start_note()
            child = os.fork()
            if not child:
                engine = self.fence._app

                def dying(environ, start_response):
                    if environ["REQUEST_METHOD"] == "PUT":
                        if after:
                            list(engine(environ, start_response))
                        os._exit(9)
                    return engine(environ, start_response)
                try:
                    self.f.app = write_fence.WriteFence(dying, self.journal)
                    self.send(attempt, expected=204)
                finally:
                    os._exit(1)
            self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9)
            self.assertIsNotNone(restore_attempts.writing(self.journal, attempt))
            self.assertEqual(self.settle(attempt).status, status)

    def test_only_exactly_the_noted_write_passes(self):
        attempt, before = self.start_note(), self.capture()
        other = self.old.revisions[0].payload.decode().replace("Original", "Something else")
        for wrong in (dict(text=other), dict(path=OTHER), dict(path="/fixture/calendar/new.ics"),
                      dict(HTTP_IF_MATCH=None), dict(HTTP_IF_MATCH="*"), dict(HTTP_IF_NONE_MATCH="*"),
                      dict(method="DELETE", text=""), dict(path="/fixture/other/a.ics"),
                      {write_fence.HEADER: "0" * 32}, {write_fence.HEADER: ""},
                      {write_fence.HEADER: write_fence.CHECK}):
            self.send(attempt, expected=412, **wrong)
        self.assertEqual(self.capture(), before)
        self.assertEqual(self.open(), (attempt,))
        self.send(attempt, expected=204)
        self.send(attempt, expected=412)

    def test_restore_refuses_a_server_without_a_fence(self):
        self.f.app = self.fence._app
        result = self.apply()
        self.assertNoWrite(result)
        self.assertEqual((result.reason, self.open()), ("no_write_fence", ()))

    def test_restore_refuses_when_the_note_is_dropped_on_the_way(self):
        """Otherwise the write would pass as an ordinary one, and could be late."""
        def dropping(environ, start_response):
            environ.pop(write_fence.HEADER, None)
            return self.fence(environ, start_response)
        self.f.app = dropping
        result = self.apply()
        self.assertNoWrite(result)
        self.assertEqual((result.reason, self.open()), ("no_write_fence", ()))

    def test_restore_refuses_a_fence_of_another_journal(self):
        with tempfile.TemporaryDirectory() as folder:
            journal = base.RecoveryJournal(Path(folder) / "other.sqlite", codec=self.journal.codec)
            self.f.app = write_fence.WriteFence(self.fence._app, journal)
            self.addCleanup(self.f.app.close)
            self.assertEqual(self.apply().reason, "no_write_fence")

    def test_stopped_fence_no_longer_counts(self):
        self.assertTrue(write_fence.is_alive(self.journal, self.fence.instance))
        self.fence.close()
        self.assertFalse(write_fence.is_alive(self.journal, self.fence.instance))
        self.assertEqual(self.apply().reason, "no_write_fence")
        self.assertFalse(write_fence.is_alive(self.journal, "../../etc/passwd"))

    def test_ordinary_requests_pass_unchanged(self):
        self.change("Ordinary edit")
        self.assertIn("Ordinary edit", self.body())
        self.assertNotIn(write_fence.SEEN, self.f.request("GET", PATH, expected=200)[0])
        self.f.request("DELETE", PATH, expected=200)
        self.assertEqual(self.journal.usage()["restore_attempt_count"], 0)

    def test_broken_journal_lets_no_noted_write_through(self):
        attempt, before = self.start_note(), self.body()
        with patch("services.dav_policy.restore_attempts.admit", side_effect=sqlite3.OperationalError):
            self.send(attempt, expected=412)
        self.assertEqual(self.body(), before)

    def test_engine_error_still_ends_the_write(self):
        def failing(environ, start_response):
            raise RuntimeError("engine failed")
        attempt = self.start_note()
        engine, self.fence._app = self.fence._app, failing
        with self.assertRaises(RuntimeError):
            self.send(attempt, expected=204)
        self.fence._app = engine
        self.assertIsNone(restore_attempts.writing(self.journal, attempt))
        self.assertEqual(self.settle(attempt).status, "not_applied")


if __name__ == "__main__":
    unittest.main()
