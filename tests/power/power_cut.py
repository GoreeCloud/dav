# SPDX-License-Identifier: GPL-3.0-or-later
"""Cut the power at many moments of a restore and look at what is left.

A small ext4 disk sits on dm-log-writes, which records every write and every
flush. Three restores run on it. Then the disk is rebuilt as it would be after
a power cut: everything up to one flush, and from the writes after it either
none, all or a random part, in pieces of 4 KiB. On each such disk DAV starts
again and must find:

 - the collection exactly as before or as after the restore;
 - after a restore that was reported as done, only the "after";
 - a note for every restore that changed something;
 - at most one open note, which can be settled with the right outcome;
 - a history that is whole: the next restore works.

With --break the flushes of one part are taken away. Then the checks must fail,
or they would prove nothing.

Needs root, loop devices and the dm-log-writes kernel module. Meant for a
throwaway machine, such as a GitHub runner. Uses made-up data only.
"""
import argparse
from base64 import b64encode
from collections import Counter
from contextlib import contextmanager
import io
import logging
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from radicale import config  # noqa: E402

from services.dav_policy import restore_attempts  # noqa: E402
from services.dav_policy.collection_restore import (  # noqa: E402
    apply_collection, preview_collection_restore, preview_collection_undo)
from services.dav_policy.dav_observation import capture_observed  # noqa: E402
from services.dav_policy.encrypted_recovery import FixturePayloadCodec  # noqa: E402
from services.dav_policy.engine import DavEngine  # noqa: E402
from services.dav_policy.family_spaces import FamilyPolicyStore, Grant  # noqa: E402
from services.dav_policy.guarded_restore import apply_observed_restore, settle_attempt  # noqa: E402
from services.dav_policy.observation_history import record_observation  # noqa: E402
from services.dav_policy.observed_restore import preview_observed_restore  # noqa: E402
from services.dav_policy.policy_gate import FixturePolicyGate  # noqa: E402
from services.dav_policy.recovery import RecoveryJournal  # noqa: E402
from services.dav_policy.write_fence import WriteFence  # noqa: E402

SCOPE = dict(account="fixture", collection="calendar")
WHO = dict(actor="parent", device="phone", now=10)
KEY = b"\x07" * 32
ITEMS = 12
DISK = 64 * 2**20
FLUSH, DISCARD, MARK = 1, 4, 8


class Violation(Exception):
    pass


def run(*command):
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


def event(name, summary):
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\n"
            f"BEGIN:VEVENT\r\nUID:{name}\r\nDTSTAMP:20261215T000000Z\r\nDTSTART:20270115T100000Z\r\n"
            f"SUMMARY:{summary}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


class NoFlush(RecoveryJournal):
    def _connect(self, *, flush=True):
        return super()._connect(flush=False)


class Site:
    """Engine, fence and history on one disk, started from what is there."""

    def __init__(self, folder, broken=None):
        settings = config.load([])
        settings.update({"storage": {"filesystem_folder": str(folder / "store"),
                                     "filesystem_fsync": str(broken != "engine")},
                         "auth": {"type": "none"}, "rights": {"type": "owner_only"}, "web": {"type": "none"}},
                        "power cut test", privileged=True)
        (folder / "history").mkdir(mode=0o700, exist_ok=True)
        journal = NoFlush if broken == "history" else RecoveryJournal
        self.journal = journal(folder / "history" / "journal.sqlite", codec=FixturePayloadCodec(KEY))
        self.app = WriteFence(DavEngine(settings), self.journal)
        self.store = FamilyPolicyStore(self.journal)
        self.gate = FixturePolicyGate(self.store)

    def request(self, method, path, body="", *, expected, mime="application/xml", **headers):
        raw = body.encode()
        environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": str(len(raw)),
                   "CONTENT_TYPE": mime, "wsgi.input": io.BytesIO(raw), "HTTP_DEPTH": "0",
                   "HTTP_AUTHORIZATION": "Basic " + b64encode(b"fixture:made-up").decode(), **headers}
        setup_testing_defaults(environ)
        answer = {}

        def start(status, pairs, exc_info=None):
            answer.update(code=int(status.split()[0]), headers=dict(pairs))
        content = b"".join(self.app(environ, start))
        if answer["code"] != expected:
            raise RuntimeError(f"{method} {path}: {answer['code']}")
        return answer["headers"], content.decode()

    def put(self, name, summary, expected=201):
        self.request("PUT", f"/fixture/calendar/{name}.ics", event(name, summary),
                     expected=expected, mime="text/calendar")

    def capture(self):
        return capture_observed(self.request, **SCOPE)

    def contents(self):
        return {r.resource: r.payload for r in self.capture().revisions}

    def restore(self, receipt, policy):
        preview = preview_collection_restore(self.journal, self.request, self.capture(), receipt_id=receipt, **SCOPE)
        return apply_collection(self.gate, self.request, preview, policy_revision=policy, **WHO)

    def undo(self, run_id, policy):
        preview = preview_collection_undo(self.journal, self.request, self.capture(), run_id=run_id, **SCOPE)
        return apply_collection(self.gate, self.request, preview, policy_revision=policy, **WHO)

    def restore_one(self, receipt, policy):
        preview = preview_observed_restore(self.journal, self.capture(), resource="item00.ics",
                                           receipt_id=receipt, **SCOPE)
        return apply_observed_restore(self.gate, self.request, preview, policy_revision=policy, **WHO)


def prepare(folder):
    """The first state: some items changed, one deleted, one added later."""
    site = Site(folder)
    site.store.create(**SCOPE)
    policy = site.store.add_grant("fixture", "calendar", "1", Grant(
        "parent", "phone", frozenset({"write", "recover", "delete"}), 1000)).revision
    site.request("PROPFIND", "/fixture/", expected=207)
    site.request("MKCALENDAR", "/fixture/calendar/", expected=201)
    for i in range(ITEMS):
        site.put(f"item{i:02}", "Original")
    receipt = record_observation(site.journal, site.capture(), **SCOPE)
    for i in range(ITEMS - 2):
        site.put(f"item{i:02}", "Changed", 204)
    site.request("DELETE", f"/fixture/calendar/item{ITEMS - 1:02}.ics", expected=200)
    site.put("new", "Added later")
    state = site.contents()
    site.app.close()
    return receipt, policy, state


def work(folder, receipt, policy, mark, broken):
    """Restore everything, undo that, restore one item. Returns each state."""
    site, states, results = Site(folder, broken), [], []
    for number, action in enumerate((
            lambda: site.restore(receipt, policy),
            lambda: site.undo(results[0].run_id, policy),
            lambda: site.restore_one(receipt, policy)), 1):
        mark(f"start-{number}")
        results.append(action())
        mark(f"done-{number}")
        if results[-1].status != "restored":
            raise RuntimeError(f"restore {number}: {results[-1]}")
        states.append(site.contents())
    site.app.close()
    return states


def check(folder, receipt, policy, states, begun, done):
    """Start again after the cut. Returns what was found, or raises Violation."""
    site = Site(folder)
    try:
        now = site.contents()
        # How many restores are visible: all reported ones, and perhaps the next.
        visible = next((i for i in range(done, begun + 1) if states[i] == now), None)
        if visible is None:
            print("  states that match:", [i for i, s in enumerate(states) if s == now],
                  "notes:", site.journal.usage()["restore_attempt_count"], "items:", len(now),
                  "differs from expected in:", sorted(k for k in now.keys() | states[done].keys()
                                                      if now.get(k) != states[done].get(k)))
            raise Violation("a restore that was reported as done is gone" if now in states[:done]
                            else "the collection is neither the old nor the new one")
        noted = site.journal.usage()["restore_attempt_count"]
        if noted < visible:
            raise Violation("something was restored without a note")
        still_open = restore_attempts.open_attempts(site.journal, **SCOPE)
        if len(still_open) > 1:
            raise Violation("more than one open note")
        for attempt in still_open:
            result = settle_attempt(site.gate, site.request, attempt, policy_revision=policy, **WHO)
            wanted = "restored" if noted == visible else "not_applied"
            if (result.status, result.attempt_open) != (wanted, False):
                raise Violation(f"the note was settled as {result.status} instead of {wanted}")
        if site.contents() != now:
            raise Violation("settling changed the collection")
        after = site.restore(receipt, policy)
        if after.status not in ("restored", "nothing_to_do") or site.contents() != states[1]:
            raise Violation(f"the next restore ended as {after.status}")
        return "new" if visible == begun else "old", "open" if still_open else "closed"
    finally:
        site.app.close()


def read_log(file):
    """Entries of dm-log-writes as (flags, offset, data)."""
    with open(file, "rb") as log:
        magic, version, count, size = struct.unpack("<QQQI", log.read(28))
        if (magic, version) != (0x6A736677736872, 1):
            raise RuntimeError("not a log of dm-log-writes")
        position, entries = size, []
        for _ in range(count):
            log.seek(position)
            block = log.read(size)
            sector, sectors, flags, length = struct.unpack("<QQQQ", block[:32])
            position += size
            if flags & MARK:
                entries.append((flags, 0, block[32:32 + length]))
            elif flags & DISCARD:
                entries.append((flags, sector * size, bytes(sectors * size)))
            else:
                entries.append((flags, sector * size, log.read(sectors * size)))
                position += sectors * size
        return entries


def write(disk, entries):
    with open(disk, "r+b") as f:
        for flags, offset, data in entries:
            if not flags & MARK:
                f.seek(offset)
                f.write(data)


def pieces(entries):
    return [(flags, offset + i, data[i:i + 4096]) for flags, offset, data in entries
            if not flags & (MARK | DISCARD) for i in range(0, len(data), 4096)]


def progress(entries, begun, done):
    """How many restores had begun, and were reported as done, after these."""
    for flags, _, data in entries:
        if flags & MARK:
            kind, _, number = data.decode("ascii").strip("\0\n").partition("-")
            if kind == "start":
                begun = int(number)
            elif kind == "done":
                done = int(number)
    return begun, done


@contextmanager
def mounted(source, folder, *options):
    folder.mkdir(exist_ok=True)
    run("mount", *options, str(source), str(folder))
    try:
        yield folder
    finally:
        run("umount", str(folder))


def record(area, broken):
    """Run the restores on the recorded disk. Returns the start and the log."""
    disk, log, name = area / "disk", area / "log", "dav-power-cut"
    for file, size in ((disk, DISK), (log, 2**30)):
        with open(file, "wb") as f:
            f.truncate(size)
    run("mkfs.ext4", "-q", "-E", "lazy_itable_init=0,lazy_journal_init=0", str(disk))
    with mounted(disk, area / "mount", "-o", "loop") as folder:
        receipt, policy, state = prepare(folder)
    start = disk.read_bytes()
    devices = []
    try:
        for file in (disk, log):
            devices.append(run("losetup", "--find", "--show", str(file)))
        run("dmsetup", "create", name, "--table", f"0 {DISK // 512} log-writes {' '.join(devices)}")
        try:
            with mounted(f"/dev/mapper/{name}", area / "mount") as folder:
                states = [state, *work(folder, receipt, policy,
                                       lambda text: run("dmsetup", "message", name, "0", "mark", text), broken)]
        finally:
            run("dmsetup", "remove", "--retry", name)
    finally:
        for device in devices:
            run("losetup", "--detach", device)
    return start, read_log(log), receipt, policy, states


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--break", dest="broken", choices=("engine", "history"))
    parser.add_argument("--parts", type=int, default=3, help="random parts after each flush")
    parser.add_argument("--seed", type=int, default=20261224)
    options = parser.parse_args()
    logging.disable(logging.CRITICAL)
    chance, found, problems, cuts = random.Random(options.seed), Counter(), Counter(), 0
    with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
        area = Path(folder)
        start, entries, receipt, policy, states = record(area, options.broken)
        disk, cut = area / "rebuilt", area / "cut"
        disk.write_bytes(start)
        ends = [i for i, (flags, _, _) in enumerate(entries) if flags & FLUSH]
        begun = done = position = 0
        for end, following in zip(ends, ends[1:] + [len(entries)]):
            write(disk, entries[position:end + 1])
            begun, done = progress(entries[position:end + 1], begun, done)
            position = end + 1
            # The power fails somewhere before the next flush. Any part of
            # these writes may be on the disk, even when a restore was already
            # reported as done, so everything it needs must be flushed by now.
            later = entries[position:following]
            begun_now, done_now = progress(later, begun, done)
            if not begun_now:
                continue
            parts = [[], later]
            for _ in range(options.parts):
                share = chance.random()
                parts.append([p for p in pieces(later) if chance.random() < share])
            for kind, part in enumerate(parts):
                cuts += 1
                run("cp", "--sparse=always", str(disk), str(cut))
                write(cut, part)
                try:
                    with mounted(cut, area / "mount", "-o", "loop") as at:
                        found[(begun_now, *check(at, receipt, policy, states, begun_now, done_now))] += 1
                except Violation as problem:
                    problems[str(problem)] += 1
                    print(f"  cut after flush entry {end} of {len(entries)}, with {'none all'.split()[kind] if kind < 2 else 'some'}"
                          f" of {len(later)} later writes, restores begun {begun_now} done {done_now}: {problem}", flush=True)
                except Exception as problem:
                    problems[f"DAV does not start or work: {type(problem).__name__}: {problem}"] += 1
    print(f"{cuts} power cuts between {len(ends)} flushes, {sum(problems.values())} problems")
    for (number, state, note), count in sorted(found.items()):
        print(f"  restore {number}: {count} times the {state} collection, note {note}")
    for problem, count in problems.most_common(10):
        print(f"  PROBLEM {count} times: {problem[:300]}")
    if options.broken:
        print("noticed" if problems else "MISSED", "- no flushes in the", options.broken)
        return not problems
    # Without both sides of every restore the cuts missed the moments that matter.
    if not all(any(k[:2] == (n, s) for k in found) for n in (1, 2, 3) for s in ("old", "new")):
        print("  the cuts did not hit both sides of every restore")
        return True
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main())
