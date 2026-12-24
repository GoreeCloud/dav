# SPDX-License-Identifier: GPL-3.0-or-later
"""Safety behavior that DAV relies on from its storage engine.

Radicale 3.9.3 fails these; 3.9.4 passes. They stop an engine downgrade or a
bad merge from bringing the problems back. Synthetic data, no listener.
"""
from base64 import b64encode
import importlib.util
import io
from pathlib import Path
import unittest
import wsgiref.util

from radicale import app

spec = importlib.util.spec_from_file_location(
    "engine_safety_fixture", Path(__file__).with_name("test_installed_roundtrip.py"))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def event(*lines):
    return "\r\n".join((
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Synthetic fixture//EN",
        "BEGIN:VEVENT", "UID:engine", "DTSTAMP:20261215T000000Z",
        "DTSTART:20270115T100000Z", "DTEND:20270115T110000Z", "SUMMARY:Synthetic",
        *lines, "END:VEVENT", "END:VCALENDAR", ""))


class EngineSafetyTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.InstalledRoundTrip()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def status(self, method, path, user, password, body="", mime="application/xml"):
        data = body.encode()
        env = {"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": str(len(data)),
               "CONTENT_TYPE": mime, "wsgi.input": io.BytesIO(data), "HTTP_DEPTH": "0",
               "HTTP_AUTHORIZATION": "Basic " + b64encode(f"{user}:{password}".encode()).decode()}
        wsgiref.util.setup_testing_defaults(env)
        seen = []
        b"".join(self.f.app(env, lambda status, *_: seen.append(int(status.split()[0]))))
        return seen[0]

    def put(self, value):
        return self.status("PUT", "/fixture/calendar/x.ics", "fixture", self.f.password,
                           value, "text/calendar")

    def test_stored_hash_is_not_a_password(self):
        stored = "$y$synthetic$not-a-real-hash"
        passwords = self.f.root / "credentials"
        passwords.write_text(passwords.read_text() + f"other:{stored}\n")
        self.f.app = app.Application(self.f.cfg)
        self.assertEqual(self.status("PROPFIND", "/other/", "other", stored), 401)
        self.assertEqual(self.status("PROPFIND", "/fixture/", "fixture", self.f.password), 207)

    def test_hidden_line_break_cannot_add_a_property(self):
        self.f.request("MKCALENDAR", "/fixture/calendar/", expected=201)
        self.assertEqual(self.put(event()), 201)
        hidden = event("ATTENDEE;ENCODING=QUOTED-PRINTABLE:mailto:a@example.invalid=0D=0ARRULE:FREQ=3DDAILY")
        self.assertEqual(self.put(hidden), 400)

    def test_repeat_that_never_advances_is_refused(self):
        self.f.request("MKCALENDAR", "/fixture/calendar/", expected=201)
        self.assertEqual(self.put(event("RRULE:FREQ=DAILY;INTERVAL=1;COUNT=3")), 201)
        self.assertEqual(self.put(event("RRULE:FREQ=DAILY;INTERVAL=0;COUNT=3")), 400)


if __name__ == "__main__":
    unittest.main()
