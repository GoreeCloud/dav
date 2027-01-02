# SPDX-License-Identifier: GPL-3.0-or-later
"""For the administrator, on the server itself:

    python -m services.dav_policy.admin SETTINGS COMMAND ...

    prepare                                     make the data folder and the key
    add calendar|contacts OWNER/NAME TITLE      make a calendar or address book
    allow PERSON OWNER/NAME read|write|full [--days N] [--device NAME]
    withdraw PERSON OWNER/NAME [--device NAME]
    link PERSON ISSUER SUBJECT                  let someone at Identity use an account
    unlink ISSUER SUBJECT
    waiting                                     who signed in at Identity and has no account here
    let-in ID ACCOUNT NAME                      with a calendar and an address book
    turn-away ID                                not now
    call PERSON NAME                            what others see, such as "Shared by Anna"
    changes OWNER/NAME [--item NAME]            the latest hundred
    go-back OWNER/NAME --change N | --at TIME [--item NAME] [--do CODE]
                                                as it was just before that change, or at that
                                                time, such as 2026-12-24T18:00-06:00. Without
                                                a code it only shows what would happen
    undo OWNER/NAME RUN [--do CODE]             the same for taking a go-back back
    devices                                     list all device passwords
    add-device PERSON NAME read|full [--days N] make one and show it once
    withdraw-device ID
    remove-person PERSON                        withdraw all devices, the link and the access to places of others
    copy FOLDER                                 a complete copy, while it runs
    check-copy FOLDER
    restore-copy FOLDER                         into an empty data folder

"write" is everything but deleting. Answers are JSON. It works while the
server runs. Whoever can run this may do everything with DAV: it needs the
same user account and the key file.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import sys
import time

from . import snapshot_copy
from .device_keys import FULL, READ
from .going_back import GoingBack
from .management import Management, Refused
from .privacy import PERSON, Grant
from .server import BadSettings, Site, read_key, read_settings, use_private_log

_ALLOW = {"read": READ, "write": FULL - {"delete"}, "full": FULL}
_TAGS = {"calendar": "VCALENDAR", "contacts": "VADDRESSBOOK"}


def _place(text):
    owner, slash, name = text.partition("/")
    if not slash or not owner or not name or "/" in name:
        raise argparse.ArgumentTypeError("use OWNER/NAME")
    return owner, name


def _days(text):
    days = int(text)
    if not 1 <= days <= 3660:
        raise argparse.ArgumentTypeError("use 1 to 3660 days")
    return days


def _moment(text):
    when = datetime.fromisoformat(text)
    if when.tzinfo is None:
        raise argparse.ArgumentTypeError("say how far the time is from UTC, such as 2026-12-24T18:00-06:00")
    return int(when.timestamp())


def _parser():
    parser = argparse.ArgumentParser(prog="dav-admin", usage=__doc__)
    parser.add_argument("settings")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, *arguments, days=None, device=False):
        sub = commands.add_parser(name)
        for argument, options in arguments:
            sub.add_argument(argument, **options)
        if days:
            sub.add_argument("--days", type=_days, default=days)
        if device:
            sub.add_argument("--device", default=PERSON)
    plain, place = {}, {"type": _place}
    command("prepare")
    command("add", ("kind", {"choices": sorted(_TAGS)}), ("place", place), ("title", plain))
    command("allow", ("person", plain), ("place", place), ("access", {"choices": sorted(_ALLOW)}), days=3660, device=True)
    command("withdraw", ("person", plain), ("place", place), device=True)
    command("link", ("person", plain), ("issuer", plain), ("subject", plain))
    command("unlink", ("issuer", plain), ("subject", plain))
    command("waiting")
    command("let-in", ("id", plain), ("account", plain), ("name", plain))
    command("turn-away", ("id", plain))
    command("call", ("person", plain), ("name", plain))
    command("devices")
    command("changes", ("place", place), ("--item", plain))
    command("go-back", ("place", place), ("--change", {"type": int}), ("--at", {"type": _moment}), ("--item", plain), ("--do", plain))
    command("undo", ("place", place), ("run", plain), ("--do", plain))
    command("add-device", ("person", plain), ("name", plain), ("access", {"choices": ["full", "read"]}), days=366)
    command("withdraw-device", ("id", plain))
    command("remove-person", ("person", plain))
    for name in ("copy", "check-copy", "restore-copy"):
        command(name, ("folder", plain))
    return parser


def prepare(settings):
    """Never replaces anything that is there."""
    data, key = Path(settings["data"]), Path(settings["key_file"])
    if data.resolve() in key.resolve().parents:
        # A copy of the data must not carry its own key.
        raise BadSettings("keep the key file outside the data folder")
    data.mkdir(mode=0o700, exist_ok=True)
    if any(data.iterdir()):
        raise BadSettings("the data folder is not empty")
    with open(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as file:
        file.write(secrets.token_bytes(32))
        file.flush()
        os.fsync(file.fileno())
    (data / "history").mkdir(mode=0o700)
    (data / "store").mkdir(mode=0o700)
    Site(settings)
    return {"prepared": str(data), "keep_safe": str(key)}


def _devices(site, now):
    return [{"id": k.key_id, "person": k.actor, "name": k.device, "access": "full" if set(k.actions) == FULL else "read",
             "expires_at": k.expires_at, "active": k.usable(now)} for k in site.keys.list()]


def run(settings, given, *, now):
    if given.command == "prepare":
        return prepare(settings)
    if given.command == "check-copy":
        return snapshot_copy.check(given.folder, read_key(settings["key_file"]))
    if given.command == "restore-copy":
        done = snapshot_copy.restore(given.folder, settings["data"], read_key(settings["key_file"]))
        # A device that was withdrawn after the copy was made works again.
        return done | {"look_at_these_devices": _devices(Site(settings), now)}
    site = Site(settings)
    if given.command == "copy":
        return snapshot_copy.make(site, given.folder, now=now)
    if given.command == "add":
        owner, name = given.place
        site.engine.create_collection(owner, name, _TAGS[given.kind], given.title)
        site.policies.create(owner, name)
        return {"added": f"/{owner}/{name}/"}
    if given.command == "allow":
        until = now + given.days * 86400
        policy = site.policies.current(*given.place)
        site.policies.set_grant(*given.place, policy.revision, Grant(
            given.person, given.device, _ALLOW[given.access], until))
        return {"allowed": given.access, "until": until}
    if given.command == "withdraw":
        policy = site.policies.current(*given.place)
        site.policies.revoke_grant(*given.place, policy.revision, given.person, given.device)
        return {"withdrawn": True}
    if given.command == "link":
        site.people.link(given.issuer, given.subject, given.person)
        return {"linked": given.person}
    if given.command == "unlink":
        site.people.unlink(given.issuer, given.subject)
        return {"unlinked": True}
    if given.command == "waiting":
        return site.people.waiting(now=now)
    if given.command == "let-in":
        return Management(site).let_in(given.id, given.account, given.name, now=now)
    if given.command == "turn-away":
        Management(site).turn_away(given.id)
        return {"turned_away": True}
    if given.command == "call":
        site.names.call(given.person, given.name)
        return {"called": site.names.of(given.person)}
    if given.command == "changes":
        devices = {k.key_id: f"{k.actor}, {k.device}" for k in site.keys.list()}
        return [c | {"at": datetime.fromtimestamp(c["at"], timezone.utc).isoformat(), "who": devices.get(c["who"])}
                for c in site.history.list(*given.place, item=given.item)]
    if given.command == "undo":
        with GoingBack(site, now=now) as back:
            return back.undo(*given.place, given.run, code=given.do)
    if given.command == "go-back":
        if (given.change is None) == (given.at is None):
            raise ValueError("use either --change or --at")
        before = given.change if given.at is None else site.history.first_after(*given.place, given.at)
        if before is None:
            return {"would": [], "stays": [], "nothing_changed_since_then": True}
        with GoingBack(site, now=now) as back:
            return back.go(*given.place, before, item=given.item, code=given.do)
    if given.command == "devices":
        return _devices(site, now)
    if given.command == "remove-person":
        # First the devices: they work without Identity.
        withdrawn = [k.key_id for k in site.keys.list() if k.actor == given.person and k.usable(now)]
        for key_id in withdrawn:
            site.keys.revoke(key_id, now=now)
        unlinked = site.people.unlink_actor(given.person)
        Management(site).withdraw_everywhere(given.person)
        site.names.forget(given.person)
        return {"withdrawn_devices": len(withdrawn), "unlinked": unlinked}
    if given.command == "add-device":
        key, password = site.keys.issue(actor=given.person, device=given.name, now=now, expires_at=now + given.days * 86400,
                                        actions=FULL if given.access == "full" else READ)
        return {"id": key.key_id, "user": key.actor, "password": password}
    site.keys.revoke(given.id, now=now)
    return {"withdrawn": True}


def main(arguments):
    given = _parser().parse_args(arguments)
    os.umask(0o077)
    use_private_log()
    try:
        answer = run(read_settings(given.settings), given, now=int(time.time()))
    except (BadSettings, ValueError, KeyError, OSError, Refused) as problem:
        print(f"not done: {problem}", file=sys.stderr)
        return 1
    print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
