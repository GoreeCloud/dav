# SPDX-License-Identifier: GPL-3.0-or-later
"""The real pages, management and storage of DAV with a made-up family and a made-up Identity, for a real browser.

Only on this computer, and everything is gone when it ends. Prints its address,
and then ends or pauses the connection when told to on its input.
"""
from base64 import b64encode
from html import escape
import io
from pathlib import Path
from socketserver import ThreadingMixIn
import ssl
import sys
import tempfile
from threading import Thread
import time
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer
from wsgiref.util import setup_testing_defaults

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tests/backend")]
import test_admin_page as page_tests  # noqa: E402
from identity_stand_in import certificate  # noqa: E402
from test_admin_api import event  # noqa: E402

from services.dav_policy.device_keys import FULL  # noqa: E402
from services.dav_policy.privacy import PERSON, Grant  # noqa: E402
from services.dav_policy.write_fence import WriteFence  # noqa: E402

DAY = 86400


class Family(page_tests.AdminPageTests):
    """The same parts as in the tests, with a real clock."""

    now = property(lambda self: int(time.time()), lambda self, value: None)

    def runTest(self):
        pass


class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def fill(site, now):
    """Entries, and changes to them, so that there is something to go back to."""
    with site.journal._connect() as db:
        db.execute("UPDATE kept_since SET at=?", (now - 40 * DAY,))
    db.close()
    login = {}
    for person, name in (("anna", "Anna Example"), ("ben", "Ben")):
        site.names.call(person, name)
        _, word = site.keys.issue(actor=person, device=f"{person.title()}-phone", actions=FULL, now=now, expires_at=now + 300 * DAY)
        login[person] = "Basic " + b64encode(f"{person}:{word}".encode()).decode()
        policy = site.policies.current(person, "home")
        site.policies.set_grant(person, "home", policy.revision, Grant(person, PERSON, FULL, now + 3000 * DAY))
    fence, clock = WriteFence(site.engine, site.journal), site.history._clock
    for at, uid, text in ((now - 9 * DAY, "a", event("a", "Dentist", "20270112T100000Z")), (now - 8 * DAY, "b", event("b", "Soccer practice", "20270115T170000Z")),
                          (now - 7200, "a", event("a", "Dentist", "20270112T113000Z")), (now - 3600, "b", None), (now - 1800, "c", event("c", "Brunch", "20270101T110000Z"))):
        site.history._clock, raw, seen = (lambda at=at: at), (text or "").encode(), []
        environ = {"REQUEST_METHOD": "PUT" if text else "DELETE", "PATH_INFO": f"/anna/home/{uid}.ics", "CONTENT_LENGTH": str(len(raw)), "CONTENT_TYPE": "text/calendar",
                   "wsgi.input": io.BytesIO(raw), "HTTP_AUTHORIZATION": login["anna"]}
        setup_testing_defaults(environ)
        b"".join(fence(environ, lambda status, headers, _=None: seen.append(status)))
        assert seen[0].startswith("2"), seen
    site.history._clock = clock
    fence.close()


def main(folder):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate(folder))
    server = Server(("127.0.0.1", 0), Quiet)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    page_tests.ADDRESS = f"https://localhost:{server.server_port}"
    family = Family()
    family.setUp()
    try:
        site = family.app._app._management._site
        fill(site, family.now)
        # These two signed in at Identity and have no account in DAV.
        for number, name in ((20, "dora"), (21, "grandmother.with.a.long.name@example.org")):
            site.people.knock(family.identity.issuer, f"person-{number}", name, now=family.now - 600)

        def sign_in_page(form):
            code = f"code-{form['state'][:12]}"
            family.codes[code] = {name: form[name] for name in ("redirect_uri", "state", "nonce", "code_challenge")}
            to = escape(f"{form['redirect_uri']}?code={code}&state={form['state']}")
            return 200, "text/html", f'<!doctype html><title>Made-up Identity</title><p>{escape(form.get("prompt", "first"))}</p><a href="{to}">I am Anna</a>'.encode()
        family.identity.more |= {"/auth": sign_in_page, "/favicon.ico": lambda form: (404, "text/plain", b"")}
        server.set_app(family.app)
        Thread(target=server.serve_forever, daemon=True).start()
        print(page_tests.ADDRESS, flush=True)
        # Ends together with the browser test that started it.
        sys.stdin.read()
    finally:
        family.doCleanups()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as made:
        main(Path(made))
