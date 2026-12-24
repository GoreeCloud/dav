# SPDX-License-Identifier: GPL-3.0-or-later
"""Installed backend observation tests, no listener or production resources."""
import hashlib
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from services.dav_policy.dav_observation import capture_observed, parse_listing
from services.dav_policy.snapshots import Snapshot

# Reuse the existing isolated application fixture, not its test cases.
spec=importlib.util.spec_from_file_location("roundtrip_fixture",
    Path(__file__).with_name("test_installed_roundtrip.py"))
fixture=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture.InstalledRoundTrip()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.request=self.fixture.request
        self.request("MKCALENDAR","/fixture/calendar/",expected=201)

    def test_observed_event_and_empty_collection(self):
        empty=capture_observed(self.request,account="fixture",collection="calendar")
        self.assertEqual(empty.revisions,())
        value="BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:VEVENT\r\nUID:observed-event\r\nDTSTAMP:20261215T000000Z\r\nDTSTART:20270115T100000Z\r\nDTEND:20270115T110000Z\r\nSUMMARY:Observed event\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        self.request("PUT","/fixture/calendar/event.ics",value,expected=201,mime="text/calendar")
        observed=capture_observed(self.request,account="fixture",collection="calendar")
        self.assertEqual(len(observed.revisions),1)
        self.assertIn(b"UID:observed-event",observed.revisions[0].payload)
        self.assertFalse(observed.document()["complete"])
        with self.assertRaises(ValueError):
            Snapshot.parse(observed.document())

class BoundaryTests(unittest.TestCase):
    def test_bad_scope_never_calls_transport(self):
        request=Mock()
        with self.assertRaises(ValueError):
            capture_observed(request,account="fixture",collection="bad/name")
        request.assert_not_called()

    def test_invalid_xml_and_missing_root(self):
        for body in ("not XML",'<D:multistatus xmlns:D="DAV:"/>'):
            with self.assertRaises(ValueError):
                parse_listing(body,"/fixture/calendar/")

    def test_scope_and_duplicate_responses(self):
        tag='"'+'0'*64+'"'
        def row(path,kind=""):
            return f'<D:response><D:href>{path}</D:href><D:propstat><D:prop><D:resourcetype>{kind}</D:resourcetype><D:getetag>{tag}</D:getetag></D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>'
        root=row("/fixture/calendar/","<D:collection/>")
        item=row("/fixture/calendar/a.ics")
        for rows in (root+item+item,root+row("/other/calendar/a.ics")):
            with self.assertRaises(ValueError):
                parse_listing('<D:multistatus xmlns:D="DAV:">'+rows+'</D:multistatus>',"/fixture/calendar/")

    def test_observation_refuses_changed_listing_and_payload(self):
        path="/fixture/calendar/"
        payload="Synthetic resource"
        tag='"'+hashlib.sha256(payload.encode()).hexdigest()+'"'
        def listing(generation):
            return ('<D:multistatus xmlns:D="DAV:">'
                f'<D:response><D:href>{path}</D:href><D:propstat><D:prop>'
                f'<D:resourcetype><D:collection/></D:resourcetype><D:getetag>{generation}</D:getetag>'
                '</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>'
                f'<D:response><D:href>{path}a.ics</D:href><D:propstat><D:prop>'
                f'<D:resourcetype/><D:getetag>{tag}</D:getetag>'
                '</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>'
                '</D:multistatus>')
        first=listing('"'+('1'*64)+'"')
        second=listing('"'+('2'*64)+'"')
        for replies in (
            [({},first),({"ETag":tag},payload),({},second)],
            [({},first),({"ETag":tag},payload+" changed")],
            [({},first),({"ETag":'"'+('3'*64)+'"'},payload)],
        ):
            request=Mock(side_effect=replies)
            with self.assertRaises(ValueError):
                capture_observed(request,account="fixture",collection="calendar")

if __name__=="__main__":
    unittest.main()
