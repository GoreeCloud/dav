# SPDX-License-Identifier: GPL-3.0-or-later
"""Stand between the network and the storage engine, so that no write is late.

A client can lose the connection, look at the item, see no change and close
its note, while its write is still on the way. The fence makes that safe:

 - a write that carries a note reaches the engine only while that note is
   open, only once, and only with exactly the content that the note names;
 - it is marked in the journal before the engine sees it, and again when the
   engine has answered;
 - closing a note that was never marked shuts the door in the same step.

For a run the request has no body. The fence takes the contents from the
journal, as the note names them, and hands them to the engine as a Plan.

So a closed note is final. A note whose write is with the engine right now
cannot be closed, unless the server process that took it is gone.

Requests without a note pass unchanged. A read with the note header set to
CHECK is answered with the fence's name. This shows that the server has a
fence, and that nothing on the way drops the header, before a note exists.

The fence and the client use the same
journal file on one computer; the lock that shows a living server does not
work over network storage.
"""
import fcntl
from hashlib import sha256
import io
import os
import secrets

from . import restore_attempts
from .recovery import MAX_PAYLOAD

HEADER = "HTTP_X_GOREECLOUD_ATTEMPT"
SEEN = "X-GoreeCloud-Fence"
CHECK = "check"
PLAN = "goreecloud.restore_plan"


class Plan:
    """What a run writes: (name, text or None to remove). Shows nothing in logs."""

    def __init__(self, steps):
        self.steps = steps


def _lock_path(journal, instance):
    return journal.path.with_name(f"{journal.path.name}.fence-{instance}")


def is_alive(journal, instance):
    """True while the server process with this fence is running."""
    if type(instance) is not str or len(instance) != 32 or any(c not in "0123456789abcdef" for c in instance):
        return False
    try:
        fd = os.open(_lock_path(journal, instance), os.O_RDWR | os.O_NOFOLLOW)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def guards(journal, headers):
    """True when an answer came through a living fence of this journal."""
    return is_alive(journal, headers.get(SEEN)) if isinstance(headers, dict) else False


class WriteFence:
    """WSGI application around the storage engine."""

    def __init__(self, app, journal):
        restore_attempts._journal(journal)
        self._app, self._journal = app, journal
        self.instance = secrets.token_hex(16)
        self._path = _lock_path(journal, self.instance)
        # Take the lock first and give the file its name second, so that a
        # named file without a lock always means a server that is gone.
        early = self._path.with_name(self._path.name + ".new")
        self._fd = os.open(early, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.rename(early, self._path)

    def close(self):
        """Only after the server has stopped taking requests."""
        if self._fd is not None:
            self._path.unlink(missing_ok=True)
            os.close(self._fd)
            self._fd = None

    def __call__(self, environ, start_response):
        def answer(status, headers, exc_info=None):
            return start_response(status, [*headers, (SEEN, self.instance)], exc_info)
        attempt_id = environ.pop(HEADER, None)
        if attempt_id is None:
            return self._app(environ, start_response)
        if attempt_id == CHECK and environ["REQUEST_METHOD"] in ("GET", "PROPFIND"):
            return self._app(environ, answer)
        attempt = self._admit(environ, attempt_id)
        if attempt is None:
            answer("412 Precondition Failed", [("Content-Length", "0")])
            return [b""]
        seen = []
        try:
            # Read the whole answer: the engine must be done before the mark.
            body = self._app(environ, lambda *args: seen.append(args))
            try:
                chunks = list(body)
            finally:
                if hasattr(body, "close"):
                    body.close()
        finally:
            restore_attempts.mark_ended(self._journal, attempt)
        answer(*seen[-1])
        return chunks

    def _admit(self, environ, attempt_id):
        """Return the note when this is exactly the write that it names."""
        try:
            _, account, collection, resource = environ.get("PATH_INFO", "").split("/")
            size = int(environ.get("CONTENT_LENGTH") or 0)
            if not 0 <= size <= MAX_PAYLOAD:
                return None
            body = environ["wsgi.input"].read(size) if size else b""
            environ["wsgi.input"] = io.BytesIO(body)
            absent = restore_attempts.ABSENT

            def matches(attempt):
                if attempt.resource == restore_attempts.RUN:
                    if (resource or body or environ["REQUEST_METHOD"] != "POST"
                            or environ.get("HTTP_IF_MATCH") != attempt.before):
                        return False
                    environ[PLAN] = Plan([(name, None if target == absent else self._journal.recover(
                        account, collection, name, target).decode("utf-8")) for name, _, target in attempt.steps])
                    return True
                if attempt.resource != resource:
                    return False
                if '"' + sha256(body).hexdigest() + '"' != attempt.target_revision:
                    return False
                conditions = (environ.get("HTTP_IF_MATCH"), environ.get("HTTP_IF_NONE_MATCH"))
                expected = (None, "*") if attempt.before == absent else (attempt.before, None)
                return environ["REQUEST_METHOD"] == "PUT" and conditions == expected
            return restore_attempts.admit(self._journal, account=account, collection=collection,
                                          attempt_id=attempt_id, instance=self.instance, matches=matches)
        except Exception:
            # An unclear request or journal never lets a write through.
            return None
