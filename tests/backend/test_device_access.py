# SPDX-License-Identifier: GPL-3.0-or-later
"""Device keys and family permissions in front of the installed engine.

Anna has the calendars "home" and "private" and may do everything with both.
Her watch has a key that only reads, and "private" was withdrawn from it. Ben
may read and write "home", but not delete in it. Cleo has a calendar of her
own.
"""
from base64 import b64encode
import importlib.util
import io
import logging
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults
from xml.etree import ElementTree

spec = importlib.util.spec_from_file_location("access_base", Path(__file__).with_name("test_guarded_restore.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from services.dav_policy.access import configuration  # noqa: E402 (path set by base)
from services.dav_policy.collection_restore import apply_collection, preview_collection_restore  # noqa: E402
from services.dav_policy.recovery import MAX_PAYLOAD  # noqa: E402
from services.dav_policy.device_keys import FULL, READ, DeviceKeys  # noqa: E402
from services.dav_policy.kept_versions import KeptVersions  # noqa: E402
from services.dav_policy.privacy import PERSON  # noqa: E402

event, Grant = base.event, base.Grant
HOME, PRIVATE = "/anna/home/", "/anna/private/"
ALL = ("read", "write", "delete", "recover")


class DeviceAccessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.journal = base.RecoveryJournal(
            self.root / "journal.sqlite", codec=base.FixturePayloadCodec(base.AESGCM.generate_key(bit_length=256)))
        self.store = base.FamilyPolicyStore(self.journal)
        self.gate = base.FixturePolicyGate(self.store)
        self.keys = DeviceKeys(self.journal)
        self.time = 1000
        settings = configuration(self.root / "store", self.keys, self.gate,
                                 KeptVersions(self.journal, days=365, clock=lambda: self.time), clock=lambda: self.time)
        # The same limit for one item as in the server.
        settings.update({"auth": {"delay": "0"}, "server": {"max_resource_size": str(MAX_PAYLOAD)}}, "test")
        self.engine = base.DavEngine(settings)
        self.app = base.WriteFence(self.engine, self.journal)
        self.addCleanup(self.app.close)
        self.passwords, self.issued = {}, {}
        for actor, device in (("anna", "phone"), ("anna", "watch"), ("ben", "phone"), ("cleo", "phone")):
            self.issued[actor, device], self.passwords[actor, device] = self.keys.issue(
                actor=actor, device=device, actions=READ if device == "watch" else FULL, now=1000, expires_at=9000)
        for account, collection in (("anna", "home"), ("anna", "private"), ("cleo", "home")):
            self.store.create(account, collection)
            self.engine.create_collection(account, collection, "VCALENDAR", collection.title())
        self.grant("anna", "home", "anna", PERSON, *ALL)
        self.grant("anna", "home", "ben", PERSON, "read", "write")
        self.grant("anna", "private", "anna", PERSON, *ALL)
        self.grant("anna", "private", "anna", "watch", "read")
        self.withdraw("anna", "private", "anna", "watch")
        self.grant("cleo", "home", "cleo", PERSON, *ALL)
        self.send("PUT", HOME + "a.ics", event("a", "Dentist"), expected=201)

    def grant(self, account, collection, actor, device, *actions, until=9000):
        revision = self.store.current(account, collection).revision
        self.store.add_grant(account, collection, revision, Grant(actor, device, frozenset(actions), until))

    def withdraw(self, account, collection, actor, device):
        self.assertTrue(self.gate.revoke(account=account, collection=collection, actor=actor, device=device,
                                         expected_revision=self.store.current(account, collection).revision))

    def send(self, method, path, body="", *, expected, who=("anna", "phone"), password=None,
             mime="text/calendar", app=None, **headers):
        raw = body.encode()
        environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": str(len(raw)),
                   "CONTENT_TYPE": mime, "wsgi.input": io.BytesIO(raw), "HTTP_DEPTH": "0", **headers}
        if who:
            text = f"{who[0]}:{password or self.passwords[who]}"
            environ["HTTP_AUTHORIZATION"] = "Basic " + b64encode(text.encode()).decode()
        setup_testing_defaults(environ)
        answer = {}

        def start(status, pairs, exc_info=None):
            answer.update(code=int(status.split()[0]), headers=dict(pairs))
        content = b"".join((app or self.app)(environ, start))
        wanted = expected if isinstance(expected, tuple) else (expected,)
        self.assertIn(answer["code"], wanted, (method, path, who))
        return answer["headers"], content.decode()

    def body(self, path=HOME + "a.ics"):
        return self.send("GET", path, expected=200)[1]

    def listed(self, path, who):
        _, body = self.send("PROPFIND", path, expected=207, who=who, HTTP_DEPTH="1", mime="application/xml")
        return {r.findtext("{DAV:}href") for r in ElementTree.fromstring(body)}

    def test_shared_contract_retries_and_revocation_never_overwrite(self):
        """A queued update cannot overwrite a newer edit or cross a revoked grant."""
        path = HOME + "a.ics"
        initial, _ = self.send("GET", path, expected=200, who=("ben", "phone"))
        self.send("PUT", path, event("a", "Owner edit"), expected=204,
                  HTTP_IF_MATCH=initial["ETag"])
        current, body = self.send("GET", path, expected=200)
        self.send("PUT", path, event("a", "Stale edit"), expected=412,
                  who=("ben", "phone"), HTTP_IF_MATCH=initial["ETag"])
        self.send("PUT", path, event("a", "Duplicate create"), expected=412,
                  who=("ben", "phone"), HTTP_IF_NONE_MATCH="*")
        self.withdraw("anna", "home", "ben", PERSON)
        self.send("PUT", path, event("a", "Revoked edit"), expected=403,
                  who=("ben", "phone"), HTTP_IF_MATCH=current["ETag"])
        self.assertEqual(self.send("GET", path, expected=200), (current, body))

    def test_too_large_is_not_taken_for_changed_by_somebody_else(self):
        """An app asks about two versions after 412. With 413 it knows that trying again is of no use."""
        big = event("a", "x" * 1_100_000)
        before, body = self.send("GET", HOME + "a.ics", expected=200)
        self.send("PUT", HOME + "new.ics", event("new", "x" * 1_100_000), expected=413, HTTP_IF_NONE_MATCH="*")
        self.send("GET", HOME + "new.ics", expected=404)
        self.send("PUT", HOME + "a.ics", big, expected=413, HTTP_IF_MATCH=before["ETag"])
        self.assertEqual(self.send("GET", HOME + "a.ics", expected=200), (before, body))
        # Right after it in the same thread, a real conflict is one again.
        self.send("PUT", HOME + "a.ics", event("a", "Stale"), expected=412, HTTP_IF_MATCH='"other"')
        self.send("PUT", HOME + "a.ics", event("a", "x" * 900_000), expected=204, HTTP_IF_MATCH=before["ETag"])

    def test_shared_contract_same_uid_in_separate_accounts(self):
        """UID and filename are not a global identity."""
        path = "/cleo/home/a.ics"
        self.send("PUT", path, event("a", "Independent record"), expected=201,
                  who=("cleo", "phone"), HTTP_IF_NONE_MATCH="*")
        self.send("GET", path, expected=403)
        self.send("GET", HOME + "a.ics", expected=403, who=("cleo", "phone"))
        self.assertIn("Independent record", self.send("GET", path, expected=200,
                                                       who=("cleo", "phone"))[1])
        self.assertIn("Dentist", self.body())

    def test_shared_contract_preserves_vtodo_extensions(self):
        path = HOME + "task.ics"
        task = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\n"
                "BEGIN:VTODO\r\nUID:task-fixture\r\nDTSTAMP:20261215T000000Z\r\n"
                "DTSTART:20270115T100000Z\r\nDUE:20270115T110000Z\r\n"
                "RRULE:FREQ=WEEKLY;COUNT=3\r\nSUMMARY:Fixture\r\n"
                "X-GOREECLOUD-FIXTURE:opaque\r\nEND:VTODO\r\nEND:VCALENDAR\r\n")
        self.send("PUT", path, task, expected=201, HTTP_IF_NONE_MATCH="*")
        headers, body = self.send("GET", path, expected=200)
        for line in ("RRULE:FREQ=WEEKLY;COUNT=3", "X-GOREECLOUD-FIXTURE:opaque"):
            self.assertIn(line, body)
        self.send("PUT", path, body.replace("SUMMARY:Fixture", "SUMMARY:Updated"),
                  expected=204, HTTP_IF_MATCH=headers["ETag"])
        _, updated = self.send("GET", path, expected=200)
        self.assertIn("SUMMARY:Updated", updated)
        self.assertIn("X-GOREECLOUD-FIXTURE:opaque", updated)
        self.assertIn("RRULE:FREQ=WEEKLY;COUNT=3", updated)

    def test_each_device_can_do_what_it_was_granted(self):
        self.send("GET", HOME + "a.ics", expected=200, who=("anna", "watch"))
        self.send("GET", HOME + "a.ics", expected=200, who=("ben", "phone"))
        self.send("PUT", HOME + "a.ics", event("a", "By Ben"), expected=204, who=("ben", "phone"))
        self.send("PUT", HOME + "b.ics", event("b", "New from Ben"), expected=201, who=("ben", "phone"))
        self.assertIn("By Ben", self.body())
        self.send("DELETE", HOME + "b.ics", expected=200)

    def test_reading_device_changes_nothing(self):
        before = self.body()
        watch = dict(who=("anna", "watch"), expected=403)
        self.send("PUT", HOME + "a.ics", event("a", "x"), **watch)
        self.send("PUT", HOME + "b.ics", event("b", "x"), **watch)
        self.send("DELETE", HOME + "a.ics", **watch)
        self.send("MOVE", HOME + "a.ics", HTTP_DESTINATION="http://127.0.0.1" + HOME + "c.ics", **watch)
        self.send("PROPPATCH", HOME, "<propertyupdate xmlns='DAV:'><set><prop><displayname>x</displayname>"
                  "</prop></set></propertyupdate>", mime="application/xml", **watch)
        self.assertEqual(self.body(), before)
        self.assertEqual(self.listed(HOME, ("anna", "phone")), {HOME, HOME + "a.ics"})

    def test_deleting_and_moving_need_their_own_permission(self):
        self.send("DELETE", HOME + "a.ics", expected=403, who=("ben", "phone"))
        moved = "http://127.0.0.1" + HOME + "moved.ics"
        self.send("MOVE", HOME + "a.ics", expected=403, who=("ben", "phone"), HTTP_DESTINATION=moved)
        self.body()
        self.send("MOVE", HOME + "a.ics", expected=201, HTTP_DESTINATION=moved)
        self.assertEqual(self.listed(HOME, ("anna", "phone")), {HOME, HOME + "moved.ics"})

    def test_nobody_reaches_what_was_not_granted(self):
        self.send("PUT", PRIVATE + "p.ics", event("p", "Secret"), expected=201)
        for who in (("anna", "watch"), ("ben", "phone"), ("cleo", "phone")):
            for path in (PRIVATE, PRIVATE + "p.ics", PRIVATE + "missing.ics"):
                self.send("GET", path, expected=403, who=who)
            self.send("PROPFIND", PRIVATE, expected=(403, 207), who=who)
            self.assertNotIn("Secret", self.send("REPORT", PRIVATE, (
                "<C:calendar-query xmlns:D='DAV:' xmlns:C='urn:ietf:params:xml:ns:caldav'><D:prop><C:calendar-data/>"
                "</D:prop><C:filter><C:comp-filter name='VCALENDAR'/></C:filter></C:calendar-query>"),
                expected=403, who=who, mime="application/xml")[1])
        self.send("GET", HOME + "a.ics", expected=403, who=("cleo", "phone"))

    def test_lists_show_only_what_the_device_may_read(self):
        self.assertEqual(self.listed("/anna/", ("anna", "phone")), {"/anna/", HOME, PRIVATE})
        self.assertEqual(self.listed("/anna/", ("anna", "watch")), {"/anna/", HOME})
        for who in (("ben", "phone"), ("cleo", "phone")):
            self.send("PROPFIND", "/anna/", expected=(403, 207), who=who)
            self.assertNotIn(PRIVATE, self.send("PROPFIND", "/", expected=207, who=who, HTTP_DEPTH="1")[1])

    def test_multiget_does_not_reach_into_another_calendar(self):
        self.send("PUT", PRIVATE + "p.ics", event("p", "Secret"), expected=201)
        _, body = self.send("REPORT", HOME, (
            "<C:calendar-multiget xmlns:D='DAV:' xmlns:C='urn:ietf:params:xml:ns:caldav'><D:prop><C:calendar-data/>"
            f"</D:prop><D:href>{HOME}a.ics</D:href><D:href>{PRIVATE}p.ics</D:href></C:calendar-multiget>"),
            expected=207, who=("anna", "watch"), mime="application/xml")
        self.assertIn("Dentist", body)
        self.assertNotIn("Secret", body)

    def test_apps_cannot_create_replace_or_delete_calendars(self):
        self.send("MKCALENDAR", "/anna/extra/", expected=403)
        self.send("MKCOL", "/anna/extra/", expected=403)
        self.send("MKCALENDAR", "/dora/home/", expected=403)
        self.send("PUT", HOME, event("x", "Replaced"), expected=403)
        self.send("DELETE", HOME, expected=403)
        self.send("DELETE", "/anna/", expected=403)
        self.send("MOVE", HOME, expected=403, HTTP_DESTINATION="http://127.0.0.1/anna/other/")
        self.assertIn("Dentist", self.body())

    def test_without_a_right_password_nothing_opens(self):
        for method, path in (("GET", HOME + "a.ics"), ("PROPFIND", "/anna/"), ("PUT", HOME + "z.ics"),
                             ("DELETE", HOME + "a.ics")):
            self.send(method, path, expected=401, who=None)
            self.send(method, path, expected=401, password="wrong")
            self.send(method, path, expected=401, who=("anna", "phone"), password=self.passwords["ben", "phone"])
            self.send(method, path, expected=401, who=("nobody", "x"), password=self.passwords["ben", "phone"])

    def test_nobody_inherits_the_sign_in_of_the_request_before(self):
        """The same thread serves both."""
        self.body()
        self.send("GET", HOME + "a.ics", expected=401, who=None)
        self.body()
        self.send("GET", HOME + "a.ics", expected=401, password="wrong")

    def test_withdrawn_key_stops_the_next_request(self):
        self.keys.revoke(self.issued["ben", "phone"].key_id, now=1000)
        self.send("GET", HOME + "a.ics", expected=401, who=("ben", "phone"))
        self.body()

    def test_withdrawn_permission_stops_the_next_request(self):
        self.withdraw("anna", "home", "ben", PERSON)
        self.send("GET", HOME + "a.ics", expected=403, who=("ben", "phone"))
        self.send("GET", HOME + "a.ics", expected=200, who=("anna", "watch"))

    def test_a_device_never_has_more_than_its_person_or_its_key(self):
        # More for one device than the person has changes nothing.
        self.grant("anna", "home", "ben", "phone", *ALL)
        self.send("DELETE", HOME + "a.ics", expected=403, who=("ben", "phone"))
        self.grant("anna", "private", "ben", "phone", *ALL)
        self.send("GET", PRIVATE, expected=403, who=("ben", "phone"))
        # Nor does more than its key allows.
        self.grant("anna", "home", "anna", "watch", *ALL)
        self.send("PUT", HOME + "b.ics", event("b", "x"), expected=403, who=("anna", "watch"))
        # Less for one device counts, and only for that one.
        self.grant("anna", "home", "anna", "phone", "read")
        self.send("PUT", HOME + "b.ics", event("b", "x"), expected=403)
        self.body()

    def test_newly_shared_calendar_works_on_every_device(self):
        self.send("PROPFIND", "/cleo/home/", expected=(403, 207), who=("ben", "phone"))
        self.send("GET", "/cleo/home/x.ics", expected=403, who=("ben", "phone"))
        self.grant("cleo", "home", "ben", PERSON, "read")
        self.send("GET", "/cleo/home/x.ics", expected=404, who=("ben", "phone"))

    def test_half_done_withdrawal_opens_nothing(self):
        """For example when the program stopped in the middle of it."""
        revision = self.store.current("anna", "home").revision
        self.store.stage_revocation("anna", "home", revision, "ben", PERSON)
        for who in (("ben", "phone"), ("anna", "phone")):
            self.send("GET", HOME + "a.ics", expected=403, who=who)
        self.store.finish_revocation("anna", "home")
        self.send("GET", HOME + "a.ics", expected=403, who=("ben", "phone"))
        self.body()

    def test_key_and_permission_end_by_themselves(self):
        self.grant("cleo", "home", "ben", PERSON, "read", until=2000)
        self.send("PROPFIND", "/cleo/home/", expected=207, who=("ben", "phone"))
        self.time = 2000
        self.send("GET", "/cleo/home/", expected=403, who=("ben", "phone"))
        self.time = 9000
        self.send("GET", HOME + "a.ics", expected=401)

    def test_unreadable_permissions_refuse_and_recover(self):
        with patch.object(self.store, "current", side_effect=OSError):
            self.send("GET", HOME + "a.ics", expected=403)
            self.send("PUT", HOME + "a.ics", event("a", "x"), expected=403)
        self.assertIn("Dentist", self.body())

    def test_unreadable_keys_refuse(self):
        with patch.object(self.keys, "verify", side_effect=OSError):
            self.send("GET", HOME + "a.ics", expected=(401, 500))
        self.body()

    def test_two_devices_at_the_same_time(self):
        wrong = []

        def use(who, expected):
            try:
                for i in range(15):
                    self.send("PUT", f"{HOME}{who[1]}{i}.ics", event(f"{who[1]}{i}", "x"), expected=expected, who=who)
            except AssertionError as problem:
                wrong.append(problem)
        threads = [threading.Thread(target=use, args=a) for a in ((("anna", "phone"), 201), (("anna", "watch"), 403))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(wrong, [])
        self.assertFalse(any("watch" in href for href in self.listed(HOME, ("anna", "phone"))))

    def restore(self, who):
        scope = dict(account="anna", collection="home")

        def request(method, path, *args, mime="application/xml", **kwargs):
            return self.send(method, path, *args, who=who, mime=mime, **kwargs)
        receipt = base.record_observation(self.journal, base.capture_observed(self.request, **scope), **scope)
        self.send("PUT", HOME + "a.ics", event("a", f"Changed for {who[0]}"), expected=204)
        current = base.capture_observed(self.request, **scope)
        preview = preview_collection_restore(self.journal, self.request, current, receipt_id=receipt, **scope)
        # The client asks for Anna; the server decides for who.
        return apply_collection(self.gate, request, preview, actor="anna", device=PERSON, now=1000,
                                policy_revision=self.store.current("anna", "home").revision)

    def request(self, method, path, *args, mime="application/xml", **kwargs):
        return self.send(method, path, *args, mime=mime, **kwargs)

    def test_server_checks_the_permission_for_a_restore_itself(self):
        self.assertEqual(self.restore(("ben", "phone")).status, "not_applied")
        self.assertIn("Changed for ben", self.body())
        self.assertEqual(self.restore(("anna", "phone")).status, "restored")

    def test_passwords_stay_out_of_the_log(self):
        with self.assertLogs("radicale", logging.DEBUG) as log:
            self.body()
            self.send("GET", HOME + "a.ics", expected=401, password="dav-0-guess")
        text = "\n".join(log.output)
        self.assertNotIn(self.passwords["anna", "phone"][21:], text)
        self.assertNotIn("dav-0-guess", text)
        self.assertNotIn("Dentist", text)


if __name__ == "__main__":
    unittest.main()
