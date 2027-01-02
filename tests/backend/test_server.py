# SPDX-License-Identifier: GPL-3.0-or-later
"""The server as a program of its own, with real connections on this computer."""
from base64 import b64encode
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from services.dav_policy.server import about, BadSettings, Site, address, read_settings  # noqa: E402

EVENT = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:VEVENT\r\nUID:{0}\r\n"
         "DTSTAMP:20261215T000000Z\r\nDTSTART:20270115T100000Z\r\nSUMMARY:{1}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
HOME = "/anna/home/"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ServerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.port = free_port()
        self.settings = self.root / "dav.toml"
        self.write(listen=f"127.0.0.1:{self.port}")
        self.admin("prepare")
        self.admin("add", "calendar", "anna/home", "Home")
        self.admin("allow", "anna", "anna/home", "full")
        self.device = self.admin("add-device", "anna", "phone", "full")

    def write(self, more="", **changes):
        given = dict(data=str(self.root / "data"), key_file=str(self.root / "journal.key"), listen="127.0.0.1:1") | changes
        self.settings.write_text("".join(f"{k} = {json.dumps(v)}\n" for k, v in given.items()) + more)

    def admin(self, *arguments, code=0):
        done = subprocess.run([sys.executable, "-B", "-m", "services.dav_policy.admin", str(self.settings), *arguments],
                              cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, code, done.stderr)
        self.said = done.stderr
        return json.loads(done.stdout) if code == 0 else None

    def start(self, code=None):
        server = subprocess.Popen([sys.executable, "-B", "-m", "services.dav_policy.server", str(self.settings)],
                                  cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (server.poll() is None and server.kill(), server.communicate()))
        if code is None:
            self.assertEqual(server.stdout.readline(), "ready\n")
        else:
            self.said = server.communicate(timeout=30)[1]
            self.assertEqual(server.returncode, code)
        return server

    def send(self, method, path, body=None, *, expected, password=None, connection=None, user="anna", **headers):
        connection = connection or http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        login = b64encode(f"{user}:{password or self.device['password']}".encode()).decode()
        headers = {"Authorization": "Basic " + login, "Content-Type": "text/calendar"} | {
            k.replace("_", "-"): v for k, v in headers.items()}
        connection.request(method, path, body, headers)
        answer = connection.getresponse()
        text = answer.read().decode()
        self.assertEqual(answer.status, expected, text)
        self.headers = answer.headers
        return text

    def test_a_calendar_over_the_network_survives_a_restart_and_a_kill(self):
        server = self.start()
        self.send("PUT", HOME + "a.ics", EVENT.format("a", "Dentist"), expected=201)
        self.assertIn("Dentist", self.send("GET", HOME + "a.ics", expected=200))
        self.send("GET", HOME + "a.ics", expected=401, password="wrong")
        self.send("GET", "/ben/secret/", expected=403)
        self.send("PUT", HOME + "bad.ics", "Dentist", expected=400)
        server.send_signal(signal.SIGTERM)
        out, said = server.communicate(timeout=30)
        self.assertEqual(server.returncode, 0)
        self.assertIn("goreecloud.dav: a sign-in was refused", said)
        self.assertIn("radicale: ", said)
        for private in ("anna", "ben", "secret", "Dentist", self.device["password"]):
            self.assertNotIn(private, out + said)
        server = self.start()
        self.send("PUT", HOME + "b.ics", EVENT.format("b", "School"), expected=201)
        server.kill()
        server.wait()
        self.start()
        self.assertIn("Dentist", self.send("GET", HOME + "a.ics", expected=200))
        self.assertIn("School", self.send("GET", HOME + "b.ics", expected=200))

    def test_apps_find_the_calendars(self):
        self.start()
        self.send("GET", "/.well-known/caldav", expected=301)
        self.assertEqual(self.headers["Location"], "/")
        ask = "<propfind xmlns='DAV:'><prop><current-user-principal/></prop></propfind>"
        self.assertIn("/anna/", self.send("PROPFIND", "/", ask, expected=207, Depth="0"))
        self.assertIn(HOME, self.send("PROPFIND", "/anna/", expected=207, Depth="1"))

    def test_the_address_is_that_of_the_web_server_in_front(self):
        self.start()
        self.admin("add", "calendar", "anna/other", "Other")
        self.admin("allow", "anna", "anna/other", "full")
        self.send("PUT", HOME + "a.ics", EVENT.format("a", "x"), expected=201)
        there = "https://{}/anna/other/a.ics"
        self.send("MOVE", HOME + "a.ics", expected=502, Host="dav.test", Destination=there.format("other.test"))
        self.send("MOVE", HOME + "a.ics", expected=201, Host="dav.test", Destination=there.format("dav.test"))
        profile = self.send("GET", "/.mobileconfig", expected=200, Host="dav.test")
        self.assertNotIn("<false/>", profile)
        self.assertEqual(profile.count("UseSSL</key>"), profile.count("<true/>"))
        self.assertGreater(profile.count("UseSSL</key>"), 0)
        self.assertNotIn(self.device["password"], profile)
        self.send("GET", "/.well-known/caldav", expected=301, X_Script_Name="/other",
                  X_Forwarded_Host="other.test", X_Forwarded_Proto="http")
        self.assertEqual(self.headers["Location"], "/")

    def test_the_old_version_of_a_change_is_kept_and_ends(self):
        server = self.start()
        self.send("PUT", HOME + "a.ics", EVENT.format("a", "Dentist"), expected=201)
        self.send("PUT", HOME + "a.ics", EVENT.format("a", "School"), expected=204)
        self.send("DELETE", HOME + "a.ics", expected=200)
        # Killed, not stopped: what was kept is on the disk.
        server.kill()
        server.wait()
        changes = self.admin("changes", "anna/home")
        self.assertEqual([(c["item"], c["what"]) for c in changes], [("a.ics", "deleted"), ("a.ics", "changed"), ("a.ics", "new")])
        self.assertEqual({c["who"] for c in changes}, {"anna, phone"})
        site = Site(read_settings(self.settings))
        for change, title in zip(changes, (b"School", b"Dentist")):
            self.assertIn(title, site.journal.recover("anna", "home", "a.ics", change["old_version"]))
        with closing(site.journal._connect()) as db, db:
            db.execute("UPDATE kept_versions SET at=at-?", (366 * 86400,))
        self.start()
        self.assertEqual(self.admin("changes", "anna/home"), [])

    def test_items_may_have_any_name_that_apps_use(self):
        self.start()
        for name in ("123@example.com.ics", "a b (1).ics", "%C3%89t%C3%A9%20%E2%9C%93.ics"):
            path = HOME + name.replace(" ", "%20")
            self.send("PUT", path, EVENT.format(name, "x"), expected=201)
            self.assertIn(name.replace("@", "%40").replace(" ", "%20").replace("(", "%28").replace(")", "%29"),
                          self.send("PROPFIND", HOME, expected=207, Depth="1"))
            self.send("GET", path, expected=200)
        self.send("GET", HOME + "%C3.ics", expected=400)
        self.send("GET", HOME + "..%2F..%2Fsecret/x.ics", expected=403)

    def test_changes_by_the_administrator_count_at_once(self):
        self.start()
        self.send("GET", HOME, expected=200)
        self.admin("withdraw", "anna", "anna/home")
        self.send("GET", HOME, expected=403)
        self.admin("allow", "anna", "anna/home", "read")
        self.send("GET", HOME, expected=200)
        self.send("PUT", HOME + "a.ics", EVENT.format("a", "x"), expected=403)
        self.admin("add", "contacts", "ben/people", "People")
        self.admin("allow", "anna", "ben/people", "read")
        self.assertIn('"by": "Ben"', self.send("GET", "/.goreecloud/places", expected=200))
        self.assertEqual(self.admin("call", "ben", "Uncle Ben"), {"called": "Uncle Ben"})
        self.admin("call", "ben", "", code=1)
        self.assertIn('"by": "Uncle Ben"', self.send("GET", "/.goreecloud/places", expected=200))
        self.send("PROPFIND", "/ben/people/", expected=207)
        self.admin("withdraw-device", self.device["id"])
        self.send("GET", HOME, expected=401)
        self.assertEqual([d["active"] for d in self.admin("devices")], [False])

    def test_slow_clients_do_not_block_others(self):
        """More of them than there are workers, each with a request that never ends."""
        self.start()
        slow = []
        for i in range(30):
            s = socket.create_connection(("127.0.0.1", self.port))
            self.addCleanup(s.close)
            s.sendall(b"PUT /anna/home/x.ics HTTP/1.1\r\nHost: x\r\nContent-Length: 1000\r\n\r\nBEGIN" if i % 2 else b"GET / HT")
            slow.append(s)
        begin = time.monotonic()
        for _ in range(5):
            self.send("GET", HOME, expected=200)
        self.assertLess(time.monotonic() - begin, 10)

    def test_bounds(self):
        self.start()
        self.send("PUT", HOME + "big.ics", EVENT.format("big", "x" * 1_100_000), expected=413)
        self.send("GET", HOME + "big.ics", expected=404)
        self.send("PROPFIND", HOME, expected=431, X_Long="x" * 40_000)
        # The server may answer before everything was sent.
        s = socket.create_connection(("127.0.0.1", self.port))
        self.addCleanup(s.close)
        s.sendall(b"PUT /anna/home/x.ics HTTP/1.1\r\nHost: x\r\nContent-Length: 5000000\r\n\r\n")
        self.assertIn(b" 413 ", s.recv(100))
        self.send("GET", HOME, expected=200)

    def test_oversized_contact_is_not_a_conflict(self):
        self.admin("add", "contacts", "anna/people", "People")
        self.admin("allow", "anna", "anna/people", "full")
        self.start()
        path = "/anna/people/test.vcf"
        missing = "/anna/people/large.vcf"

        def card(uid, size):
            photo = b64encode(b"x" * size).decode("ascii")
            return ("BEGIN:VCARD\r\nVERSION:3.0\r\nUID:" + uid +
                    "\r\nFN:Synthetic Contact\r\nN:Contact;Synthetic;;;\r\nPHOTO;ENCODING=b;TYPE=JPEG:" +
                    photo + "\r\nEND:VCARD\r\n")

        small = card("test", 96 * 1024)
        large = card("test", 1024 * 1024)
        self.send("PUT", path, small, expected=201, Content_Type="text/vcard", If_None_Match="*")
        original = self.send("GET", path, expected=200)
        etag = self.headers["ETag"]
        self.send("PUT", missing, card("large", 1024 * 1024), expected=413,
                  Content_Type="text/vcard", If_None_Match="*")
        self.send("GET", missing, expected=404)
        self.send("PUT", path, large, expected=413, Content_Type="text/vcard", If_Match=etag)
        self.assertEqual(self.send("GET", path, expected=200), original)
        self.assertEqual(self.headers["ETag"], etag)
        # Real failed preconditions are still conflicts, even with large input.
        self.send("PUT", path, large, expected=412, Content_Type="text/vcard", If_None_Match="*")
        self.send("PUT", path, large, expected=412, Content_Type="text/vcard", If_Match='"stale"')
        self.admin("allow", "anna", "anna/people", "read")
        self.send("PUT", path, large, expected=403, Content_Type="text/vcard", If_Match=etag)
        self.send("PUT", path, large, expected=401, Content_Type="text/vcard", If_Match=etag, password="wrong")
        self.assertEqual([(c["item"], c["what"]) for c in self.admin("changes", "anna/people")],
                         [("test.vcf", "new")])

    def test_confusing_requests_are_refused(self):
        """Two servers must never disagree about where a request ends."""
        self.start()
        for wrong in (b"Content-Length: 5\r\nTransfer-Encoding: chunked\r\n", b"Content-Length: +5\r\n",
                      b"Transfer-Encoding: chunked, identity\r\n", b"Transfer-Encoding : chunked\r\n",
                      b"Content-Length: 5\r\nContent-Length: 6\r\n", b"Bad\nHeader: x\r\n"):
            with socket.create_connection(("127.0.0.1", self.port), timeout=20) as s:
                s.sendall(b"POST / HTTP/1.1\r\nHost: x\r\n" + wrong + b"\r\n0\r\n\r\nGET /anna/ HTTP/1.1\r\nHost: x\r\n\r\n")
                answer = s.makefile("rb").readline()
            self.assertRegex(answer, rb"^HTTP/1.[01] (400|401|405|411|501) ", wrong)

    def test_answers_name_no_software_and_show_no_errors(self):
        self.start()
        self.send("GET", "/", expected=302)
        self.send("GET", "/anna/%ff", expected=400)
        for path in ("/", HOME, "/anna/../../etc/passwd", "/.web/", "/.goreecloud/devices"):
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            connection.request("GET", path)
            answer = connection.getresponse()
            text = answer.read().decode()
            self.assertIsNone(answer.headers.get("Server"))
            self.assertNotIn("Traceback", text)
            self.assertNotIn("root:", text)

    def test_only_one_server_for_a_data_folder(self):
        self.start()
        self.write(listen=f"127.0.0.1:{free_port()}")
        self.start(code=1)
        self.assertIn("another DAV server", self.said)

    def test_socket_file(self):
        path = self.root / "dav.sock"
        self.write(listen=f"unix:{path}")
        server = self.start()
        self.assertEqual(path.stat().st_mode & 0o777, 0o660)
        server.kill()
        server.wait()
        self.start()

        class Local(http.client.HTTPConnection):
            def connect(self):
                self.sock = socket.socket(socket.AF_UNIX)
                self.sock.connect(str(path))
        self.send("GET", HOME, expected=200, connection=Local("localhost"))

    def test_needs_the_right_key_and_private_files(self):
        key = self.root / "journal.key"
        right = key.read_bytes()
        for raw, mode in ((right, 0o640), (right[:-1], 0o600), (right + b"x", 0o600), (bytes(32), 0o600)):
            key.chmod(0o600)
            key.write_bytes(raw)
            key.chmod(mode)
            self.start(code=1)
            self.assertIn("cannot start", self.said)
            self.assertNotIn("Traceback", self.said)

    def test_settings(self):
        for listen in ("0.0.0.0:80", "[::]:80", "192.168.1.5:80", "localhost:80", ":80", "127.0.0.1", "127.0.0.1:x",
                       "127.0.0.1:70000", "unix:dav.sock"):
            with self.assertRaises(BadSettings, msg=listen):
                address(listen)
        self.assertEqual(address("[::1]:80"), {"listen": "[::1]:80"})
        for more in ("debug = true\n", "[identity]\nissuer = 'x'\n",
                     "[identity]\nissuer = 'x'\nclient_key_file = '/x'\napps = []\n", "identity = 5\n","x",
                     "history = 5\n", "[history]\ndays = 0\n", "[history]\ndays = 4000\n", "[history]\ndays = true\n",
                     "[history]\nyears = 1\n"):
            self.write(more)
            with self.assertRaises(BadSettings, msg=more):
                read_settings(self.settings)
        self.write(data="relative")
        with self.assertRaises(BadSettings):
            read_settings(self.settings)

    def test_apps_learn_the_address_that_people_use(self):
        identity = "[identity]\nissuer = 'https://id.example.org/realms/family'\nclient_key_file = '/x'\napps = ['a']\n"
        for wrong in ("http://dav.example.org", "https://dav.example.org/", "https://dav.example.org/x", "https://", "dav.example.org",
                      "https://a@dav.example.org", "https://DAV.example.org", "https://dav.example.org?x", "https://dav.example.org:0",
                      "https://dav.example.org:x", ""):
            self.write(identity + f"address = {json.dumps(wrong)}\n")
            with self.assertRaises(BadSettings, msg=wrong):
                read_settings(self.settings)
        self.write(identity + "address = 5\n")
        with self.assertRaises(BadSettings):
            read_settings(self.settings)
        self.write(identity + "address = 'https://dav.example.org:8443'\n")
        self.assertEqual(about(read_settings(self.settings)["identity"]), {
            "resource": "https://dav.example.org:8443", "authorization_servers": ["https://id.example.org/realms/family"],
            "scopes_supported": ["dav.devices.manage"], "bearer_methods_supported": ["header"], "resource_name": "GoreeCloud DAV"})
        self.write(identity)
        self.assertIsNone(about(read_settings(self.settings)["identity"]))

    def test_a_phone_signs_itself_out_without_identity(self):
        self.start()
        self.assertEqual(json.loads(self.send("GET", "/.goreecloud/device", expected=200))["user"], "anna")
        self.send("GET", "/.goreecloud/devices", expected=404)
        self.send("GET", "/.well-known/oauth-protected-resource", expected=404)
        self.send("DELETE", "/.goreecloud/device", expected=204)
        self.send("GET", HOME, expected=401)

    def test_prepare_never_replaces(self):
        key = (self.root / "journal.key").read_bytes()
        self.admin("prepare", code=1)
        self.write(data=str(self.root / "second"))
        self.admin("prepare", code=1)
        self.assertEqual((self.root / "journal.key").read_bytes(), key)
        self.write(data=str(self.root / "third"), key_file=str(self.root / "third/journal.key"))
        self.admin("prepare", code=1)
        self.assertIn("outside the data folder", self.said)
        for path in (self.root / "data", self.root / "data/history", self.root / "data/store", self.root / "journal.key"):
            self.assertEqual(path.stat().st_mode & 0o077, 0, path)

    def test_wrong_orders_to_the_admin_tool(self):
        for order in (("add", "calendar", "anna/home", "x"), ("add", "calendar", "anna/../x", "x"), ("allow", "ben", "ben/none", "read"),
                      ("withdraw", "ben", "anna/home"), ("withdraw-device", "0" * 16), ("add-device", "anna", "phone", "read")):
            code = 2 if "anna/../x" in order else 1
            self.admin(*order, code=code)
            self.assertNotIn("Traceback", self.said)
        self.admin("link", "anna", "https://id.example/realms/family", "person-1")
        self.admin("link", "ben", "https://id.example/realms/family", "person-1", code=1)
        self.admin("unlink", "https://id.example/realms/family", "person-1")


if __name__ == "__main__":
    unittest.main()
