# SPDX-License-Identifier: GPL-3.0-or-later
"""Two devices sync a calendar and an address book with vdirsyncer.

vdirsyncer is an independent program and knows nothing about DAV. It gets an
address, a name and a device password, and finds everything else by itself.
The server runs as a program of its own.

Usage: sync_two_devices.py <python with DAV> <vdirsyncer>. Made-up data only.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
EVENT = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:VEVENT\r\nUID:{0}\r\n"
         "DTSTAMP:20261215T000000Z\r\nDTSTART:20270115T100000Z\r\nSUMMARY:{1}\r\n{2}END:VEVENT\r\nEND:VCALENDAR\r\n")
REPEAT = ("RRULE:FREQ=WEEKLY;COUNT=5\r\nBEGIN:VALARM\r\nACTION:DISPLAY\r\nDESCRIPTION:Reminder\r\n"
          "TRIGGER:-PT15M\r\nEND:VALARM\r\n")
CARD = "BEGIN:VCARD\r\nVERSION:3.0\r\nUID:{0}\r\nFN:{1}\r\nN:{1};;;;\r\nEND:VCARD\r\n"
CONFIG = """
[general]
status_path = "{folder}/status/"

[pair calendar]
a = "local_calendar"
b = "dav_calendar"
collections = ["{calendar}"]
conflict_resolution = null

[storage local_calendar]
type = "filesystem"
path = "{folder}/calendars/"
fileext = ".ics"

[storage dav_calendar]
type = "caldav"
url = "{url}"
username = "{user}"
password = "{password}"

[pair contacts]
a = "local_contacts"
b = "dav_contacts"
collections = ["people"]
conflict_resolution = null

[storage local_contacts]
type = "filesystem"
path = "{folder}/contacts/"
fileext = ".vcf"

[storage dav_contacts]
type = "carddav"
url = "{url}"
username = "{user}"
password = "{password}"
"""


class Device:
    def __init__(self, folder, program, url, made, calendar="home"):
        self.folder, self.program = folder, program
        self.home, self.people = folder / "calendars" / calendar, folder / "contacts/people"
        folder.mkdir()
        self.config = folder / "config"
        self.config.write_text(CONFIG.format(folder=folder, url=url, calendar=calendar, **made))
        self.config.chmod(0o600)

    def run(self, *arguments, answer="", fails=False):
        done = subprocess.run([self.program, "-c", str(self.config), *arguments], input=answer, text=True,
                              capture_output=True, timeout=120, env=os.environ | {"HOME": str(self.folder)})
        if fails != bool(done.returncode):
            raise SystemExit(f"vdirsyncer {arguments} ended with {done.returncode}:\n{done.stdout}{done.stderr}")
        return done.stdout + done.stderr

    def sync(self, **options):
        return self.run("sync", **options)

    def files(self):
        return [f for folder in (self.home, self.people) for f in folder.iterdir()]

    def items(self):
        """The title of each item by its UID."""
        found = {}
        for file in self.files():
            lines = file.read_text().splitlines()
            uid = next(line[4:] for line in lines if line.startswith("UID:"))
            found[uid] = next(line.partition(":")[2] for line in lines if line.startswith(("SUMMARY:", "FN:")))
        return found

    def file(self, uid):
        return next(f for f in self.files() if f"UID:{uid}" in f.read_text().splitlines())


def expect(what, found, wanted):
    if found != wanted:
        raise SystemExit(f"{what}:\n  found  {found}\n  wanted {wanted}")
    print("ok -", what, flush=True)


def main(python, vdirsyncer):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        settings = root / "dav.toml"
        settings.write_text(f'data = "{root}/data"\nkey_file = "{root}/journal.key"\nlisten = "127.0.0.1:{port}"\n')

        def admin(*arguments):
            return json.loads(subprocess.run([python, "-B", "-m", "services.dav_policy.admin", str(settings), *arguments],
                                             cwd=ROOT, check=True, capture_output=True, text=True).stdout)
        admin("prepare")
        for kind, name in (("calendar", "anna/home"), ("contacts", "anna/people"), ("calendar", "anna/private")):
            admin("add", kind, name, name.title())
            admin("allow", "anna", name, "full")
        server = subprocess.Popen([python, "-B", "-m", "services.dav_policy.server", str(settings)],
                                  cwd=ROOT, stdout=subprocess.PIPE, text=True)
        try:
            if server.stdout.readline() != "ready\n":
                raise SystemExit("the server did not start")
            use(admin, vdirsyncer, root, f"http://127.0.0.1:{port}/")
        finally:
            server.terminate()
            server.wait(30)
        expect("the server stops cleanly", server.returncode, 0)


def use(admin, vdirsyncer, root, url):
    phone, tablet = (Device(root / name, vdirsyncer, url, admin("add-device", "anna", name, "full"))
                     for name in ("phone", "tablet"))
    for device in (phone, tablet):
        device.run("discover", answer="y\n" * 10)
    expect("both devices find the calendar and the address book", (phone.items(), tablet.items()), ({}, {}))

    (phone.home / "a.ics").write_text(EVENT.format("a", "Dentist", ""), newline="")
    (phone.home / "b.ics").write_text(EVENT.format("b", "Football", REPEAT), newline="")
    (phone.people / "c.vcf").write_text(CARD.format("c", "Grandma Émilie"), newline="")
    # vdirsyncer refuses to pass on that a whole address book became empty.
    (phone.people / "u.vcf").write_text(CARD.format("u", "Uncle"), newline="")
    phone.sync()
    tablet.sync()
    expect("new items reach the other device", tablet.items(),
           {"a": "Dentist", "b": "Football", "c": "Grandma Émilie", "u": "Uncle"})
    kept = tablet.file("b").read_text().splitlines()
    expect("repetition and reminder are kept", [line for line in REPEAT.splitlines() if line not in kept], [])

    tablet.file("a").write_text(EVENT.format("a", "Dentist moved", ""), newline="")
    phone.file("c").unlink()
    tablet.sync()
    phone.sync()
    tablet.sync()
    now = {"a": "Dentist moved", "b": "Football", "u": "Uncle"}
    expect("a change and a deletion reach the other device", (phone.items(), tablet.items()), (now, now))

    phone.file("b").write_text(EVENT.format("b", "Phone", ""), newline="")
    tablet.file("b").write_text(EVENT.format("b", "Tablet", ""), newline="")
    phone.sync()
    expect("two changes to one item are noticed", "conflict" in tablet.sync(fails=True).lower(), True)
    phone.sync()
    expect("and neither is lost", (phone.items()["b"], tablet.items()["b"]), ("Phone", "Tablet"))

    watch = Device(root / "watch", vdirsyncer, url, admin("add-device", "anna", "watch", "read"))
    watch.run("discover", answer="y\n" * 10)
    watch.sync()
    now = {"a": "Dentist moved", "b": "Phone", "u": "Uncle"}
    expect("a reading device gets everything", watch.items(), now)
    (watch.home / "w.ics").write_text(EVENT.format("w", "From the watch", ""), newline="")
    watch.sync(fails=True)
    phone.sync()
    expect("and changes nothing", phone.items(), now)

    admin("withdraw-device", next(d["id"] for d in admin("devices") if d["name"] == "watch"))
    (phone.home / "d.ics").write_text(EVENT.format("d", "Secret party", ""), newline="")
    phone.sync()
    watch.sync(fails=True)
    expect("a withdrawn device gets nothing new", "d" in watch.items(), False)

    # Ben has no calendar of his own. Anna's appears among his as soon as he may use it.
    admin("allow", "ben", "anna/home", "full")
    admin("add", "contacts", "ben/people", "People")
    admin("allow", "ben", "ben/people", "full")
    ben = Device(root / "ben", vdirsyncer, url, admin("add-device", "ben", "phone", "full"), calendar="anna~home")
    found = ben.run("discover", answer="y\n" * 10)
    expect("another person's app finds the shared calendar, and only that", ('"anna~home"' in found, "private" in found), (True, False))
    ben.sync()
    now = {"a": "Dentist moved", "b": "Phone", "d": "Secret party"}
    expect("and gets what is in it", ben.items(), now)
    (ben.home / "g.ics").write_text(EVENT.format("g", "From Ben", ""), newline="")
    ben.file("d").unlink()
    ben.sync()
    phone.sync()
    expect("both change the same calendar", phone.items(), {"a": "Dentist moved", "b": "Phone", "g": "From Ben", "u": "Uncle"})
    admin("withdraw", "ben", "anna/home")
    (phone.home / "h.ics").write_text(EVENT.format("h", "Not for Ben", ""), newline="")
    phone.sync()
    ben.sync(fails=True)
    expect("without the permission nothing new arrives", "h" in ben.items(), False)


if __name__ == "__main__":
    main(*(str(Path(p).absolute()) for p in sys.argv[1:3]))
