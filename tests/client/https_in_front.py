# SPDX-License-Identifier: GPL-3.0-or-later
"""Two devices sync over HTTPS: Caddy in one container, DAV in another.

Usage: https_in_front.py <DAV image> <Caddy image> <vdirsyncer>

Uses deploy/container/Caddyfile, with a certificate that Caddy makes itself.
DAV has no network. Caddy reaches it through the socket file and listens only
on this computer. Everything is deleted at the end. Made-up data only.
"""
from base64 import b64encode
import http.client
import json
import os
from pathlib import Path
import plistlib
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time

import sync_two_devices as sync
from sync_two_devices import EVENT, expect

ROOT = Path(__file__).resolve().parents[2]
NAME = f"goreecloud-dav-https-test-{os.getpid()}"
SAFE = ("--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64", "--memory", "256m")
FOLDERS = {"settings": "/etc/goreecloud-dav", "data": "/var/lib/goreecloud-dav", "run": "/run/goreecloud-dav"}
SETTINGS = "/etc/goreecloud-dav/dav.toml"


def docker(*arguments, **options):
    done = subprocess.run(["docker", *arguments], capture_output=True, text=True, timeout=120, **options)
    if done.returncode:
        raise SystemExit(f"docker {arguments[:2]} failed:\n{done.stdout}{done.stderr}")
    return done.stdout + done.stderr if arguments[0] == "logs" else done.stdout


def wait_for(what, check):
    for _ in range(120):
        if check():
            return
        time.sleep(0.5)
    raise SystemExit(f"{what} did not happen in a minute")


class Site:
    """Connections to the port on this computer, but with another name."""
    def __init__(self, port, ca, name):
        self.port, self.name = port, name
        self.trust = ssl.create_default_context(cafile=ca)

    def send(self, method, path, body=None, **headers):
        connection = http.client.HTTPSConnection(self.name, 443, timeout=20)
        connection.sock = self.trust.wrap_socket(socket.create_connection(("127.0.0.1", self.port), 20),
                                                 server_hostname=self.name)
        connection.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        answer = connection.getresponse()
        text = answer.read()
        connection.close()
        return answer.status, text, answer.headers


def main(image, caddy, vdirsyncer):
    mounts = [part for key, place in FOLDERS.items() for part in ("--volume", f"{NAME}-{key}:{place}")]
    try:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run(image, caddy, vdirsyncer, root, mounts)
    finally:
        subprocess.run(["docker", "rm", "--force", f"{NAME}-dav", f"{NAME}-caddy"], capture_output=True)
        subprocess.run(["docker", "volume", "rm", *(f"{NAME}-{key}" for key in FOLDERS)], capture_output=True)


def run(image, caddy, vdirsyncer, root, mounts):
    def admin(*arguments):
        return json.loads(docker("run", "--rm", "--network", "none", *SAFE, *mounts, "--tmpfs", "/tmp:uid=10001,mode=0700",
                                 "--entrypoint", "/opt/dav/bin/python", image,
                                 "-m", "services.dav_policy.admin", SETTINGS, *arguments))
    docker("run", "--rm", "--interactive", "--network", "none", *SAFE, *mounts, "--entrypoint", "/opt/dav/bin/python",
           image, "-c", f"import sys; open({SETTINGS!r}, 'x').write(sys.stdin.read())",
           input='data = "/var/lib/goreecloud-dav/data"\nkey_file = "/etc/goreecloud-dav/journal.key"\n'
                 'listen = "unix:/run/goreecloud-dav/dav.sock"\n')
    admin("prepare")
    for kind, name in (("calendar", "anna/home"), ("contacts", "anna/people"), ("calendar", "anna/private")):
        admin("add", kind, name, name.title())
        admin("allow", "anna", name, "full")
    # As in real use: the running server cannot change its settings or its key.
    docker("run", "--detach", "--name", f"{NAME}-dav", "--network", "none", *SAFE,
           "--volume", f"{NAME}-settings:/etc/goreecloud-dav:ro", *mounts[2:], "--tmpfs", "/tmp:uid=10001,mode=0700", image)
    wait_for("the start of DAV", lambda: "ready" in docker("logs", f"{NAME}-dav"))

    # Caddy's own certificate. Nothing asks for a public one.
    (root / "Caddyfile").write_text((ROOT / "deploy/container/Caddyfile").read_text().replace(
        "{\n", "{\n\tlocal_certs\n\tskip_install_trust\n", 1))
    (root / "Caddyfile").chmod(0o644)
    docker("run", "--detach", "--name", f"{NAME}-caddy", *SAFE, "--cap-add", "NET_BIND_SERVICE",
           "--user", "10001:10001", "--publish", "127.0.0.1::443", "--env", "DAV_NAME=localhost, dav.test",
           "--volume", f"{root / 'Caddyfile'}:/etc/caddy/Caddyfile:ro", "--volume", f"{NAME}-run:/run/goreecloud-dav",
           "--tmpfs", "/data:uid=10001,mode=0700", "--tmpfs", "/config:uid=10001,mode=0700", caddy)
    port = int(docker("port", f"{NAME}-caddy", "443/tcp").rpartition(":")[2])
    ca = root / "ca.crt"

    def certificate():
        done = subprocess.run(["docker", "exec", f"{NAME}-caddy", "cat", "/data/caddy/pki/authorities/local/root.crt"],
                              capture_output=True)
        ca.write_bytes(done.stdout)
        return done.returncode == 0 and b"END CERTIFICATE" in done.stdout
    try:
        wait_for("a certificate", certificate)
    except SystemExit:
        print(docker("logs", f"{NAME}-caddy"), file=sys.stderr)
        raise
    site = Site(port, ca, "dav.test")

    def answers():
        try:
            return site.send("GET", "/anna/home/")[0] == 401
        except OSError:
            return False
    wait_for("an answer over HTTPS", answers)
    print("ok - without a sign-in the answer over HTTPS is no", flush=True)

    sync.CONFIG = sync.CONFIG.replace('url = "{url}"', f'url = "{{url}}"\nverify = "{ca}"')
    sync.use(admin, vdirsyncer, root, f"https://localhost:{port}/")

    # With the usual port, as phones will see it.
    laptop = admin("add-device", "anna", "laptop", "full")
    login = {"Authorization": "Basic " + b64encode(f"{laptop['user']}:{laptop['password']}".encode()).decode()}
    status, _, headers = site.send("PUT", "/anna/home/m.ics", EVENT.format("m", "Move me", ""),
                                   Content_Type="text/calendar", **login)
    expect("an item is saved", status, 201)
    expect("browsers are told to stay with HTTPS", "max-age=" in (headers["Strict-Transport-Security"] or ""), True)
    expect("an item can move to another calendar",
           site.send("MOVE", "/anna/home/m.ics", Destination="https://dav.test/anna/private/m.ics", **login)[0], 201)
    expect("but not to another server",
           site.send("MOVE", "/anna/private/m.ics", Destination="https://other.test/anna/home/m.ics", **login)[0], 502)
    profile = plistlib.loads(site.send("GET", "/.mobileconfig", **login)[1])["PayloadContent"]
    expect("a profile for Apple devices uses HTTPS",
           {(p.get("CalDAVUseSSL", p.get("CardDAVUseSSL")), p.get("CalDAVPort", p.get("CardDAVPort"))) for p in profile},
           {(True, 443)})
    lies = {"X_Forwarded_Host": "other.test", "X_Forwarded_Proto": "http", "X_Script_Name": "/other"}
    expect("a client cannot lie about the address",
           site.send("GET", "/.well-known/caldav", **lies, **login)[2]["Location"], "/")
    try:
        big = site.send("PUT", "/anna/home/big.ics", b"x" * 5_000_000, **login)[0]
    except OSError:  # refused before all of it was sent
        big = 413
    expect("a request that is too large is refused", big, 413)

    docker("stop", f"{NAME}-dav")
    expect("while DAV is down, the answer is an error and not an empty calendar",
           site.send("GET", "/anna/home/m.ics", **login)[0], 502)
    logs = docker("logs", f"{NAME}-dav") + docker("logs", f"{NAME}-caddy")
    expect("no log names a person, a calendar or a password",
           re.findall(rf"anna|private|Dentist|{laptop['password']}|Basic ", logs), [])
    docker("start", f"{NAME}-dav")
    wait_for("the return of DAV", lambda: site.send("GET", "/anna/private/m.ics", **login)[0] == 200)
    print("ok - after a restart everything is there again", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], str(Path(sys.argv[3]).absolute()))
