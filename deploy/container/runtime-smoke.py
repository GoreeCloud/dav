# SPDX-License-Identifier: GPL-3.0-or-later
"""Check a built image from the inside. Made-up data, no network.

check-image.sh runs it in a container with a read-only root and temporary
folders for the settings, the data and the socket file.
"""
from base64 import b64encode
import http.client
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

CONF, DATA, RUN = Path("/etc/goreecloud-dav"), Path("/var/lib/goreecloud-dav"), Path("/run/goreecloud-dav")
SETTINGS, SOCKET = CONF / "dav.toml", RUN / "dav.sock"
ITEM = "/ann/home/a.ics"
EVENT = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:VEVENT\r\n"
         "UID:image-check\r\nDTSTAMP:20261215T000000Z\r\nDTSTART:20270115T100000Z\r\n"
         "SUMMARY:{}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
SERVER = [sys.executable, "-m", "services.dav_policy.server", str(SETTINGS)]


def admin(*arguments):
    done = subprocess.run([sys.executable, "-m", "services.dav_policy.admin", str(SETTINGS), *arguments],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


class Connection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(10)
        self.sock.connect(str(SOCKET))


def call(method, path, body=None, person=None, **headers):
    if person:
        login = f"{person['user']}:{person['password']}"
        headers["Authorization"] = "Basic " + b64encode(login.encode()).decode()
    connection = Connection("localhost")
    connection.request(method, path, body, {"Content-Type": "text/calendar", "Depth": "0"} | {
        name.replace("_", "-"): value for name, value in headers.items()})
    answer = connection.getresponse()
    text = answer.read().decode()
    connection.close()
    return answer.status, text


class Server:
    def __enter__(self):
        self.process = subprocess.Popen(SERVER, stdout=subprocess.PIPE, text=True)
        assert self.process.stdout.readline() == "ready\n", "the server did not start"
        return self

    def __exit__(self, *_):
        self.process.terminate()
        assert self.process.wait(30) == 0


assert (os.getuid(), os.getgid()) == (10001, 10001)
assert os.statvfs("/").f_flag & os.ST_RDONLY
assert sys.version_info[:2] == (3, 12)
assert (version("Radicale"), version("vobject"), version("cryptography"), version("PyJWT"), version("waitress")) == (
    "3.9.4", "0.9.12", "51.0.1", "2.15.1", "3.0.2")
for name in ("pip", "pytest", "setuptools", "aiohttp"):
    try:
        version(name)
    except PackageNotFoundError:
        continue
    raise AssertionError(f"{name} is present")
assert not shutil.which("pip") and not shutil.which("apk") and not os.path.exists("/build")
code = Path("/opt/dav/app/services/dav_policy")
assert (code / "server.py").is_file() and not any(os.access(p, os.W_OK) for p in (code, *code.iterdir()))
assert not Path("/opt/dav/app/tests").exists()
print("PASS: not root, read-only, exact versions, no installers, no tests")

done = subprocess.run(SERVER, capture_output=True, text=True, timeout=60)
assert done.returncode == 1 and "cannot start" in done.stderr and "Traceback" not in done.stderr
print("PASS: without settings it does not start")

SETTINGS.write_text(f'data = "{DATA}/data"\nkey_file = "{CONF}/journal.key"\nlisten = "unix:{SOCKET}"\n')
admin("prepare")
for name in ("ann", "ben"):
    admin("add", "calendar", f"{name}/home", "Home")
    admin("allow", name, f"{name}/home", "full")
ann, ben = (admin("add-device", name, "phone", "full") for name in ("ann", "ben"))
with Server():
    assert call("GET", ITEM)[0] == 401
    assert call("GET", ITEM, person=ann | {"password": "guess"})[0] == 401
    assert call("PUT", ITEM, EVENT.format("First"), ann)[0] == 201
    assert "SUMMARY:First" in call("GET", ITEM, person=ann)[1]
    assert call("GET", ITEM, person=ben)[0] == call("PUT", ITEM, EVENT.format("Ben"), ben)[0] == 403
    assert call("PUT", ITEM, EVENT.format("Stale"), ann, If_Match='"old"')[0] == 412
    assert call("DELETE", "/ann/home/", person=ann)[0] == 403
    print("PASS: a person reaches only their own calendar, and a stale save is refused")
    admin("copy", str(DATA / "copy"))
    assert call("DELETE", ITEM, person=ann)[0] == 200
shutil.rmtree(DATA / "data")
admin("restore-copy", str(DATA / "copy"))
with Server():
    assert "SUMMARY:First" in call("GET", ITEM, person=ann)[1]
    admin("withdraw-device", ann["id"])
    assert call("GET", ITEM, person=ann)[0] == 401
print("PASS: a copy made while it runs brings everything back, and a withdrawn device is out at once")
