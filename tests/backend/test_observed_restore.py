# SPDX-License-Identifier: GPL-3.0-or-later
from dataclasses import replace
from hashlib import sha256
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.dav_observation import Observation, capture_observed
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.recovery import RecoveryJournal, Revision
from services.dav_policy.observation_history import record_observation
from services.dav_policy.observed_restore import (
    preview_observed_restore, revalidate_observed_restore)

spec = importlib.util.spec_from_file_location("restore_fixture",
    Path(__file__).with_name("test_installed_roundtrip.py"))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def revision(name, data):
    return Revision(name, '"' + sha256(data).hexdigest() + '"', data)


class PreviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.j = RecoveryJournal(Path(temp.name)/"history.sqlite",
            codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256)))
        self.old = Observation("fixture", "calendar", '"'+"0"*64+'"',
                               (revision("a.ics", b"old"),))
        self.current = replace(self.old, generation='"'+"1"*64+'"',
                               revisions=(revision("a.ics", b"new"),))
        self.rid = record_observation(self.j, self.old,
                    account="fixture", collection="calendar")

    def preview(self, current=None, **changes):
        args = dict(account="fixture", collection="calendar",
                    resource="a.ics", receipt_id=self.rid)
        return preview_observed_restore(self.j,
                    self.current if current is None else current, **(args|changes))

    def test_preview_and_revalidation(self):
        before = self.j.usage()
        p = self.preview()
        self.assertEqual(p.expected_current, self.current.revisions[0].revision)
        self.assertEqual(p.target_revision, self.old.revisions[0].revision)
        self.assertEqual(p.status, "preview_only")
        self.assertEqual(revalidate_observed_restore(self.j,p,self.current),p)
        self.assertEqual(before,self.j.usage())
        self.assertFalse(hasattr(p,"payload"))

    def test_already_current(self):
        self.assertEqual(self.preview(self.old).status,"already_current")

    def test_unobserved_resource_not_assumed_absent(self):
        with self.assertRaises(ValueError):
            self.preview(replace(self.current,revisions=()))

    def test_wrong_scope(self):
        with self.assertRaises(ValueError):
            self.preview(collection="other")

    def test_missing_target(self):
        with self.assertRaises(ValueError):
            self.preview(replace(self.current,revisions=(revision("b.ics",b"new"),)),
                         resource="b.ics")

    def test_stale_generation_and_revision(self):
        p=self.preview()
        for current in (replace(self.current,generation='"'+"2"*64+'"'),
                        replace(self.current,revisions=(revision("a.ics",b"newer"),))):
            with self.assertRaises(ValueError):
                revalidate_observed_restore(self.j,p,current)

    def test_tampered_preview(self):
        with self.assertRaises(ValueError):
            revalidate_observed_restore(self.j,replace(self.preview(),target_size=100),self.current)

    def test_bad_current_payload(self):
        with self.assertRaises(ValueError):
            self.preview(replace(self.current,revisions=(replace(self.current.revisions[0],payload=b"x"),)))

    def test_missing_receipt(self):
        with self.assertRaises(KeyError):
            self.preview(receipt_id="0"*64)


class InstalledPreviewTest(unittest.TestCase):
    def test_real_backend_change_invalidates_preview(self):
        f=fixture.InstalledRoundTrip()
        f.setUp()
        self.addCleanup(f.doCleanups)
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        j=RecoveryJournal(Path(temp.name)/"history.sqlite",
            codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256)))
        f.request("MKCALENDAR","/fixture/calendar/",expected=201)
        path="/fixture/calendar/a.ics"
        value="BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:VEVENT\r\nUID:restore-preview\r\nDTSTAMP:20261215T000000Z\r\nDTSTART:20270115T100000Z\r\nDTEND:20270115T110000Z\r\nSUMMARY:Original synthetic\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        f.request("PUT",path,value,expected=201,mime="text/calendar")
        def capture():
            return capture_observed(f.request,account="fixture",collection="calendar")
        original=capture()
        rid=record_observation(j,original,account="fixture",collection="calendar")
        f.request("PUT",path,value.replace("Original synthetic","Updated synthetic"),
            expected=204,mime="text/calendar",HTTP_IF_MATCH=original.revisions[0].revision)
        current=capture()
        p=preview_observed_restore(j,current,account="fixture",collection="calendar",
                                   resource="a.ics",receipt_id=rid)
        self.assertEqual(revalidate_observed_restore(j,p,capture()),p)
        f.request("PUT",path,value.replace("Original synthetic","Another synthetic"),
            expected=204,mime="text/calendar",HTTP_IF_MATCH=current.revisions[0].revision)
        with self.assertRaises(ValueError):
            revalidate_observed_restore(j,p,capture())
        _,body=f.request("GET",path,expected=200)
        self.assertIn("Another synthetic",body)

if __name__=="__main__":
    unittest.main()
