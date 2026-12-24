# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure restores of a large made-up calendar. Not a unit test.

Usage: measure_large_collection.py [items] [scenario ...]
Scenarios: some (20 items changed), all (every item changed), gone (every
item deleted). Client, fence and engine run in one process, so a network
would add its own time. The engine does not check the password here, because
hashing it for every request would hide everything else.
"""
from contextlib import contextmanager
import importlib.util
from pathlib import Path
import resource
import sys
import time

spec = importlib.util.spec_from_file_location("base", Path(__file__).with_name("test_guarded_restore.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

from services.dav_policy.collection_restore import apply_collection, preview_collection_restore  # noqa: E402

SCOPE = base.SCOPE


def calendar(count, summary):
    events = "".join(base.event(f"item{i:05}", f"{summary} {i}").split("//EN\r\n")[1].removesuffix("END:VCALENDAR\r\n")
                     for i in range(count))
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\n{events}END:VCALENDAR\r\n"


def timed(name, action):
    begin = time.monotonic()
    result = action()
    print(f"  {name}: {time.monotonic() - begin:.1f} s", flush=True)
    return result


def main(count, scenarios):
    for scenario in scenarios:
        test = base.GuardedRestoreTests()
        test.setUp()
        try:
            print(f"{count} items, {scenario}")
            test.f.cfg.update({"auth": {"type": "none"}}, "measurement", privileged=True)
            test.fence._app = base.DavEngine(test.f.cfg)

            def fill(summary, number=count):
                test.f.request("PUT", "/fixture/calendar/", calendar(number, summary), expected=201, mime="text/calendar")
            fill("Original")
            old = timed("read everything", test.capture)
            receipt = timed("keep it in the history", lambda: base.record_observation(test.journal, old, **SCOPE))
            if scenario == "some":
                for item in old.revisions[:20]:
                    test.f.request("PUT", "/fixture/calendar/" + item.resource,
                                   item.payload.decode().replace("Original", "Changed"), expected=204, mime="text/calendar")
            else:
                fill("Changed", count if scenario == "all" else 0)
            now = test.capture()
            preview = timed("preview", lambda: preview_collection_restore(
                test.journal, test.f.request, now, receipt_id=receipt, **SCOPE))
            test.grant("write", "recover")
            waiting = []
            engine = test.fence._app
            lock = engine._storage.acquire_lock

            @contextmanager
            def measured(mode, *args, **kwargs):
                with lock(mode, *args, **kwargs):
                    begin = time.monotonic()
                    yield
                    if mode == "w":
                        waiting.append(time.monotonic() - begin)
            engine._storage.acquire_lock = measured
            result = timed(f"restore {len(preview.steps)} items", lambda: apply_collection(
                test.gate, test.f.request, preview, policy_revision=test.policy, actor="parent",
                device="phone", now=10))
            print(f"  other devices had to wait: {max(waiting):.1f} s")
            assert result.status == "restored", result.reason
            assert test.capture().revisions == old.revisions
            size = sum(p.stat().st_size for p in test.journal.path.parent.iterdir())
            print(f"  journal: {size / 2**20:.1f} MiB, most memory so far: "
                  f"{resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MiB", flush=True)
        finally:
            test.doCleanups()


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1000, sys.argv[2:] or ["some", "all", "gone"])
