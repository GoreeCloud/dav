# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent in-process smoke test of the installed backend with disposable data."""
import io
import tempfile
import unittest
import wsgiref.util
from pathlib import Path
from base64 import b64encode
from secrets import token_urlsafe
from passlib.hash import sha512_crypt
from radicale import config, app
import vobject

class InstalledRoundTrip(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.password=token_urlsafe(24)
        passwords=self.root/"credentials"
        passwords.write_text("fixture:"+sha512_crypt.using(rounds=5000).hash(self.password)+"\n")
        passwords.chmod(0o600)
        cfg=config.load([])
        cfg.update({"storage":{"filesystem_folder":str(self.root/"store")},
                    "auth":{"type":"htpasswd","htpasswd_filename":str(passwords),
                            "htpasswd_encryption":"autodetect"},
                    "rights":{"type":"owner_only"},
                    "web":{"type":"none"}}, "isolated fixture", privileged=True)
        self.cfg=cfg
        self.app=app.Application(cfg)
        self.request("PROPFIND","/fixture/",expected=207)

    def request(self, method, path, body="", *, expected, mime="application/xml", **headers):
        data=body.encode("utf-8")
        env={"REQUEST_METHOD":method,"PATH_INFO":path,"CONTENT_LENGTH":str(len(data)),
             "CONTENT_TYPE":mime,"wsgi.input":io.BytesIO(data),
             "HTTP_AUTHORIZATION":"Basic "+b64encode(("fixture:"+self.password).encode()).decode(),
             "HTTP_DEPTH":"0",**headers}
        wsgiref.util.setup_testing_defaults(env)
        response={}
        def start(status, pairs, exc_info=None):
            response.update(code=int(status.split()[0]),headers=dict(pairs))
        body=b"".join(self.app(env,start))
        self.assertEqual(response["code"],expected)
        return response["headers"],body.decode("utf-8")

    def test_calendar_and_task_roundtrip(self):
        self.request("MKCALENDAR","/fixture/calendar/",expected=201)
        for name, component, fields in (
            ("event","VEVENT","DTSTART:20270115T100000Z\r\nDTEND:20270115T110000Z"),
            ("task","VTODO","DUE:20270116T100000Z"),
        ):
            path=f"/fixture/calendar/{name}.ics"
            value=f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:{component}\r\nUID:{name}-fixture\r\nDTSTAMP:20261215T000000Z\r\n{fields}\r\nSUMMARY:Fixture initial\r\nEND:{component}\r\nEND:VCALENDAR\r\n"
            self.request("PUT",path,value,expected=201,mime="text/calendar")
            headers,actual=self.request("GET",path,expected=200)
            item=vobject.readOne(actual).components()
            self.assertEqual(next(item).uid.value,name+"-fixture")
            self.request("PUT",path,value.replace("Fixture initial","Fixture changed"),
                         expected=204,mime="text/calendar",HTTP_IF_MATCH=headers["ETag"])
            _,actual=self.request("GET",path,expected=200)
            self.assertIn("SUMMARY:Fixture changed",actual)
            self.request("DELETE",path,expected=200)

    def test_contact_roundtrip(self):
        self.request("MKCOL","/fixture/contacts/",'<D:mkcol xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav"><D:set><D:prop><D:resourcetype><D:collection/><C:addressbook/></D:resourcetype></D:prop></D:set></D:mkcol>',expected=201)
        path="/fixture/contacts/contact.vcf"
        value="BEGIN:VCARD\r\nVERSION:3.0\r\nUID:fixture-contact\r\nFN:Fixture Contact\r\nN:Contact;Fixture;;;\r\nEND:VCARD\r\n"
        self.request("PUT",path,value,expected=201,mime="text/vcard")
        headers,actual=self.request("GET",path,expected=200)
        self.assertEqual(vobject.readOne(actual).fn.value,"Fixture Contact")
        self.request("PUT",path,value.replace("FN:Fixture Contact","FN:Updated Fixture"),expected=204,mime="text/vcard",HTTP_IF_MATCH=headers["ETag"])
        _,actual=self.request("GET",path,expected=200)
        self.assertEqual(vobject.readOne(actual).fn.value,"Updated Fixture")
        self.request("DELETE",path,expected=200)

    def test_resource_persistence_across_application_restart(self):
        self.request("MKCALENDAR","/fixture/calendar/",expected=201)
        self.request("MKCOL","/fixture/contacts/",'<D:mkcol xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav"><D:set><D:prop><D:resourcetype><D:collection/><C:addressbook/></D:resourcetype></D:prop></D:set></D:mkcol>',expected=201)
        resources = [
            ("/fixture/calendar/event.ics","text/calendar",
             "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:VEVENT\r\nUID:persistent-event\r\nDTSTAMP:20261215T000000Z\r\nDTSTART:20270115T100000Z\r\nDTEND:20270115T110000Z\r\nSUMMARY:Persistent event\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"),
            ("/fixture/calendar/task.ics","text/calendar",
             "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:VTODO\r\nUID:persistent-task\r\nDTSTAMP:20261215T000000Z\r\nDUE:20270116T100000Z\r\nSUMMARY:Persistent task\r\nEND:VTODO\r\nEND:VCALENDAR\r\n"),
            ("/fixture/contacts/contact.vcf","text/vcard",
             "BEGIN:VCARD\r\nVERSION:3.0\r\nUID:persistent-contact\r\nFN:Persistent Contact\r\nN:Contact;Persistent;;;\r\nEND:VCARD\r\n"),
        ]
        before={}
        for path,mime,value in resources:
            self.request("PUT",path,value,expected=201,mime=mime)
            headers,body=self.request("GET",path,expected=200)
            before[path]=(headers["ETag"],body)
        # Reconstruct the application over the same disposable on-disk store.
        self.app=app.Application(self.cfg)
        for path,_,_ in resources:
            headers,body=self.request("GET",path,expected=200)
            self.assertEqual((headers["ETag"],body),before[path])
            self.request("DELETE",path,expected=200)
        self.app=app.Application(self.cfg)
        for path,_,_ in resources:
            self.request("GET",path,expected=404)

if __name__=="__main__":
    unittest.main()
