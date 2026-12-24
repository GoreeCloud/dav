# SPDX-License-Identifier: GPL-3.0-or-later
"""Check a built image from the inside. Made-up data, loopback only.

Run it in a container with no network, a read-only root and a temporary
storage folder, as shown in README.md.
"""
from base64 import b64encode
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

CONF = "/etc/goreecloud-dav/radicale.conf"
STORE = Path("/var/lib/goreecloud-dav")
URL = "http://127.0.0.1:5232"
EVENT = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:VEVENT\r\n"
         "UID:image-check\r\nDTSTAMP:20261215T000000Z\r\nDTSTART:20270115T100000Z\r\n"
         "DTEND:20270115T110000Z\r\nSUMMARY:{}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(method, path, body=None, user=None, password=None, **headers):
    request = urllib.request.Request(URL + path, data=body.encode() if body else None, method=method,
                                     headers={"Depth": "0", **headers})
    if user:
        request.add_header("Authorization", "Basic " + b64encode(f"{user}:{password}".encode()).decode())
    try:
        with opener.open(request, timeout=10) as answer:
            return answer.status, answer.read().decode(), answer.headers.get("ETag")
    except urllib.error.HTTPError as error:
        return error.code, "", None


class Server:
    def __init__(self, config):
        self.config = config

    def __enter__(self):
        self.process = subprocess.Popen([sys.executable, "-m", "radicale", "--config", self.config])
        for _ in range(100):
            assert self.process.poll() is None, "server stopped before it was ready"
            try:
                call("GET", "/")
                return self
            except urllib.error.URLError:
                time.sleep(0.2)
        raise AssertionError("server not ready")

    def __exit__(self, *_):
        self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


assert (os.getuid(), os.getgid()) == (10001, 10001)
assert os.statvfs("/").f_flag & os.ST_RDONLY
assert sys.version_info[:2] == (3, 12)
assert (version("Radicale"), version("vobject")) == ("3.9.4", "0.9.12")
for name in ("pip", "pytest", "setuptools"):
    try:
        version(name)
    except PackageNotFoundError:
        continue
    raise AssertionError(f"{name} is present")
assert not shutil.which("pip") and not shutil.which("apk")
assert not os.path.exists("/build")
assert os.access(STORE, os.W_OK) and os.access(CONF, os.R_OK) and not os.access(CONF, os.W_OK)
print("PASS: not root, read-only, exact versions, no installers")

with Server(CONF):
    assert call("PROPFIND", "/made-up/")[0] == 401
    assert call("PROPFIND", "/made-up/", user="made-up", password="guess")[0] == 401
print("PASS: the default configuration lets nobody in")

# A second configuration with two throwaway people, only inside this test.
from passlib.hash import sha512_crypt
people = {name: secrets.token_urlsafe(18) for name in ("ann", "ben")}
(STORE / "people").write_text("".join(f"{n}:{sha512_crypt.using(rounds=5000).hash(p)}\n" for n, p in people.items()))
(STORE / "test.conf").write_text(Path(CONF).read_text().replace(
    "type = denyall", f"type = htpasswd\nhtpasswd_filename = {STORE}/people\nhtpasswd_encryption = autodetect"))
ann, ben = (dict(user=n, password=p) for n, p in people.items())
item = "/ann/calendar/a.ics"
with Server(str(STORE / "test.conf")):
    assert call("PROPFIND", "/ann/", **ann)[0] == 207
    assert call("MKCALENDAR", "/ann/calendar/", **ann)[0] == 201
    assert call("PUT", item, EVENT.format("First"), **ann, **{"Content-Type": "text/calendar"})[0] == 201
    status, first, etag = call("GET", item, **ann)
    assert status == 200 and "SUMMARY:First" in first
    assert call("GET", item, **ben)[0] in (403, 404)
    assert call("PUT", item, EVENT.format("Ben"), **ben, **{"Content-Type": "text/calendar"})[0] in (403, 404)
    assert call("DELETE", item, **ben)[0] in (403, 404)
    assert call("GET", item)[0] == 401
    assert call("PUT", item, EVENT.format("Stale"), **ann, **{"Content-Type": "text/calendar", "If-Match": '"old"'})[0] == 412
print("PASS: a person reaches only their own calendar, and a stale save is refused")
with Server(str(STORE / "test.conf")):
    assert call("GET", item, **ann) == (200, first, etag)
    assert call("DELETE", item, **ann)[0] == 200
print("PASS: the calendar is unchanged after a restart")
