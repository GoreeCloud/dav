# SPDX-License-Identifier: GPL-3.0-or-later
"""Starts a DAV server for the tests of DAV Connect, runs a command, and stops the server.

Usage: for_connect.py <python with DAV> <command> [argument ...]

The command finds the address and the made-up logins in DAV_TEST. Every test takes
a calendar or address book of its own. Everything is deleted at the end.
"""
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PLACES = 120
FILL = """
import contextlib, io, json, sys
from services.dav_policy import admin
settings = sys.argv[1]
def do(*given):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        if admin.main([settings, *given]):
            raise SystemExit(f"{given} failed")
    return json.loads(out.getvalue())
do("prepare")
for i in range(int(sys.argv[2])):
    for kind, letter in (("calendar", "c"), ("contacts", "p")):
        do("add", kind, f"anna/{letter}{i}", f"{kind.title()} {i}")
        do("allow", "anna", f"anna/{letter}{i}", "full")
for kind, name, title, may in (("calendar", "family", "Family", "full"), ("calendar", "school", "School", "full"), ("calendar", "work", "Work shifts", "read"),
                               ("calendar", "old", "Old calendar", "full"), ("contacts", "people", "People", "full")):
    do("add", kind, f"cleo/{name}", title)
    do("allow", "cleo", f"cleo/{name}", may)
# Dora has nothing of her own. She may use one calendar of Anna's and look into another.
for kind, name in (("calendar", "club"), ("calendar", "plan")):
    do("add", kind, f"anna/{name}", name.title())
    do("allow", "anna", f"anna/{name}", "full")
do("allow", "dora", "anna/club", "full")
do("allow", "dora", "anna/plan", "read")
do("call", "anna", "Anna López")
cleo = {name: do("add-device", name, "phone", "full")["password"] for name in ("cleo", "dora")}
print(json.dumps(cleo | {name: do("add-device", "anna", name, "read" if name == "watch" else "full")["password"]
                  for name in ("phone", "tablet", "watch", "spare", "leaver")}))
"""


def main(python, *command):
    with tempfile.TemporaryDirectory() as temp:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        settings = Path(temp) / "dav.toml"
        settings.write_text(f'data = "{temp}/data"\nkey_file = "{temp}/journal.key"\nlisten = "127.0.0.1:{port}"\n')
        logins = json.loads(subprocess.run([python, "-B", "-c", FILL, str(settings), str(PLACES)], cwd=ROOT, check=True,
                                           stdout=subprocess.PIPE, text=True).stdout)
        about = json.dumps({"url": f"http://127.0.0.1:{port}/", "user": "anna", "places": PLACES, **logins})
        server = subprocess.Popen([python, "-B", "-m", "services.dav_policy.server", str(settings)],
                                  cwd=ROOT, stdout=subprocess.PIPE, text=True)
        try:
            if server.stdout.readline() != "ready\n":
                raise SystemExit("the server did not start")
            # On an emulator the text has to pass through two shells, so it is also there without quotes.
            return subprocess.run(command, env=os.environ | {
                "DAV_TEST": about, "DAV_TEST_PORT": str(port),
                "DAV_TEST_PLAIN": base64.urlsafe_b64encode(about.encode()).decode()}).returncode
        finally:
            server.terminate()
            server.wait(30)


if __name__ == "__main__":
    sys.exit(main(str(Path(sys.argv[1]).absolute()), *sys.argv[2:]))
