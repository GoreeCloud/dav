# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end synthetic observation-to-history and integrity checks."""
from dataclasses import replace
from hashlib import sha256
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from services.dav_policy.dav_observation import Observation, capture_observed
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.recovery import RecoveryJournal, Revision, MAX_PAYLOAD
from services.dav_policy.observation_history import preserve_observed
from services.dav_policy.snapshots import Snapshot

spec=importlib.util.spec_from_file_location("history_roundtrip_fixture",
    Path(__file__).with_name("test_installed_roundtrip.py"))
fixture=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

def rev(name, data):
    return Revision(name, '"'+sha256(data).hexdigest()+'"', data)

class PreservationTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256))
        self.j=RecoveryJournal(self.root/"history.sqlite",codec=self.codec)
        self.obs=Observation("fixture","calendar",'"'+'0'*64+'"',
                             (rev("a.ics",b"a"),rev("b.ics",b"b")))
    def save(self, observation=None, journal=None, **changes):
        return preserve_observed(journal or self.j, observation or self.obs,
                                 **(dict(account="fixture",collection="calendar")|changes))
    def test_idempotent_preservation(self):
        result=self.save()
        self.assertEqual((result.observed_count,result.payload_bytes,result.complete),(2,2,False))
        before=self.j.usage()
        self.assertEqual(self.save(),result)
        self.assertEqual(before,self.j.usage())
    def test_scope_mismatch(self):
        with self.assertRaises(ValueError):
            self.save(collection="other")
        self.assertEqual(self.j.usage()["revision_count"],0)
    def test_reject_plaintext(self):
        plain=RecoveryJournal(self.root/"plain.sqlite")
        with self.assertRaises(ValueError):
            self.save(journal=plain)
        self.assertEqual(plain.usage()["revision_count"],0)
    def test_reject_invalid_payload_and_duplicate(self):
        for rows in ((self.obs.revisions[0],replace(self.obs.revisions[1],payload=b"changed")),
                     (self.obs.revisions[0],self.obs.revisions[0]),
                     (rev("x.ics",b"x"*(MAX_PAYLOAD+1)),)):
            with self.assertRaises(ValueError):
                self.save(replace(self.obs,revisions=rows))
            self.assertEqual(self.j.usage()["revision_count"],0)
    def test_quota_failure_rolls_back_batch(self):
        small=RecoveryJournal(self.root/"limited.sqlite",codec=self.codec,max_stored_bytes=40)
        with self.assertRaises(ValueError):
            self.save(journal=small)
        self.assertEqual(small.usage()["revision_count"],0)
    def test_empty_observation_is_not_deletion(self):
        self.save()
        before=self.j.usage()
        self.assertEqual(self.save(replace(self.obs,revisions=())).observed_count,0)
        self.assertEqual(before,self.j.usage())
        with self.assertRaises(ValueError):
            Snapshot.parse(replace(self.obs,revisions=()).document())

class InstalledHistoryTest(unittest.TestCase):
    def test_history_survives_backend_update_and_removal(self):
        f=fixture.InstalledRoundTrip()
        f.setUp()
        self.addCleanup(f.doCleanups)
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        codec=FixturePayloadCodec(AESGCM.generate_key(bit_length=256))
        path=Path(t.name)/"history.sqlite"
        journal=RecoveryJournal(path,codec=codec)
        f.request("MKCALENDAR","/fixture/calendar/",expected=201)
        resource="/fixture/calendar/event.ics"
        value="BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:VEVENT\r\nUID:history-event\r\nDTSTAMP:20261215T000000Z\r\nDTSTART:20270115T100000Z\r\nDTEND:20270115T110000Z\r\nSUMMARY:First synthetic revision\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        f.request("PUT",resource,value,expected=201,mime="text/calendar")
        first=capture_observed(f.request,account="fixture",collection="calendar")
        preserve_observed(journal,first,account="fixture",collection="calendar")
        f.request("PUT",resource,value.replace("First synthetic revision","Second synthetic revision"),
                  expected=204,mime="text/calendar",HTTP_IF_MATCH=first.revisions[0].revision)
        second=capture_observed(f.request,account="fixture",collection="calendar")
        preserve_observed(journal,second,account="fixture",collection="calendar")
        self.assertNotEqual(first.revisions[0].revision,second.revisions[0].revision)
        f.request("DELETE",resource,expected=200)
        empty=capture_observed(f.request,account="fixture",collection="calendar")
        self.assertEqual(preserve_observed(journal,empty,account="fixture",collection="calendar").observed_count,0)
        reopened=RecoveryJournal(path,codec=codec)
        for observation in (first,second):
            r=observation.revisions[0]
            self.assertEqual(reopened.recover("fixture","calendar",r.resource,r.revision),r.payload)
        self.assertEqual(reopened.usage()["revision_count"],2)

if __name__=="__main__":
    unittest.main()
