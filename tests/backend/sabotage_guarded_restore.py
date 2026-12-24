# SPDX-License-Identifier: GPL-3.0-or-later
"""Break one safeguard at a time in a copy and check that a test notices.

Run with the Python environment of the backend tests. Not a unit test itself.
"""
from concurrent.futures import ThreadPoolExecutor
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

product = pathlib.Path(__file__).resolve().parents[2]
MODULE = "services/dav_policy/guarded_restore.py"
ATTEMPTS = "services/dav_policy/restore_attempts.py"
COLLECTION = "services/dav_policy/collection_restore.py"
FENCE = "services/dav_policy/write_fence.py"
# Name of what is taken away: (file if not MODULE, code, broken code).
CASES = {
    "no If-Match": ('else {"HTTP_IF_MATCH": before}', "else {}"),
    "no If-None-Match": ('{"HTTP_IF_NONE_MATCH": "*"} if', "{} if"),
    "permission not checked before looking": (
        "    if reason:\n        return _refused(reason)\n    journal", "    journal"),
    "a single write starts without permission": (
        '    if reason:\n        return RestoreResult("refused", reason, False, safety_receipt_id)\n', ""),
    "permission not checked again before the write": (
        "    if not decision.allowed:\n        still_open", "    if False:\n        still_open"),
    "removing needs only the write permission": (
        'return "delete" if target == ABSENT else "write"', 'return "write"'),
    "preview not rechecked": ("already_current = recheck(journal, current)", "already_current = False"),
    "a collection that cannot be kept is ignored": (
        '        return _refused("current_version_not_preserved")', '        safety = "0" * 64'),
    "a replaced version that is not in the history is ignored": (
        '        return RestoreResult("refused", "current_version_not_preserved", False, safety_receipt_id)', "        pass"),
    "the item is not looked at before the write": ("    if found != before:", "    if False:"),
    "answer trusted instead of a read": (
        "    found, _ = _read(request, _scope(attempt.account, attempt.collection) + attempt.resource)\n",
        "    found = attempt.target_revision\n"),
    "already current is written anyway": ("    if already_current:", "    if False:"),
    "other file types allowed": (" or resource[-4:] not in _TYPES", ""),
    "a gap in the list counts as deleted": (
        "\n            or _read(request, _scope(account, collection) + resource)[0] != ABSENT):", "):"),
    "no answer counts as deleted": (
        "        except Exception:\n            return None, None\n        return ABSENT, headers",
        "        except Exception:\n            headers = {}\n        return ABSENT, headers"),
    "a restore starts although an earlier one is open": (ATTEMPTS, "            raise UnsettledAttempt()", "            pass"),
    "a restore writes without a note": (
        '        return RestoreResult("refused", "attempt_not_recorded", False, safety_receipt_id)', "        attempt = None"),
    "an unreadable item closes the note": (
        '        return "unconfirmed", "resource_unreadable", True',
        '        return "unconfirmed", "resource_unreadable", not _finish(journal, attempt, "differs")'),
    "anyone can settle an attempt": (
        "    if not decision.allowed:\n        return RestoreResult(\"refused\", decision.reason, attempt_id=attempt.attempt_id, attempt_open=True)\n", ""),
    "a full journal keeps a note open": (ATTEMPTS, '    if stage == "started":\n        journal._check', '    if True:\n        journal._check'),
    "a run closes before its items": (
        "        if any(a.run_id == attempt.attempt_id for a in still_open):", "        if False:"),
    "other restores start during a run": (
        ATTEMPTS, "(other.resource == RUN and not own_run)", "False"),
    "a run goes on after a failed item": (COLLECTION, '        if result.status != "restored":', "        if False:"),
    "a run starts from an old preview": (COLLECTION, "    if rebuilt != preview:", "    if False:"),
    "a run starts without every permission": (COLLECTION, "    for action in needed:", "    for action in ():"),
    "an undo touches items that changed later": (
        COLLECTION, "        elif found != item.target_revision:", "        elif False:"),
    "a run accepts an unconfirmed deletion": (
        COLLECTION, "            if name not in now and before != ABSENT:", "            if False:"),
    "a restore writes to a server without a fence": (
        "    if not write_fence.guards(journal, headers):", "    if False:"),
    "a note that is dropped on the way goes unnoticed": (
        FENCE, "            return self._app(environ, start_response)\n", "            return self._app(environ, answer)\n"),
    "a note closes while its write is still on the way": (
        "        if restore_attempts.close_unadmitted(journal, attempt):", "        if False:"),
    "a note closes while the server is writing": (
        "    if instance is not None and write_fence.is_alive(journal, instance):", "    if False:"),
    "a server that is gone counts as running": (
        FENCE, "        os.close(fd)\n    return False", "        os.close(fd)\n    return True"),
    "the fence accepts a write after the note is closed": (
        ATTEMPTS, "    db.execute(\"DELETE FROM restore_open WHERE account=? AND collection=? AND attempt_id=?\",\n               (*scope, attempt.attempt_id))", "    pass"),
    "the fence accepts other content": (
        FENCE, "if '\"' + sha256(body).hexdigest() + '\"' != attempt.target_revision:", "if False:"),
    "the fence accepts another item": (FENCE, "if attempt.resource != resource:", "if False:"),
    "the fence accepts a write without its condition": (FENCE, " and conditions == expected", ""),
    "the fence does not say when the engine is done": (
        FENCE, "            restore_attempts.mark_ended(self._journal, attempt)", "            pass"),
}

def main():
    changes, lost = {}, []
    for name, (*module, old, new) in CASES.items():
        module = module[0] if module else MODULE
        source = (product / module).read_text()
        if source.count(old) != 1:
            lost.append(name)
        changes[name] = module, source.replace(old, new)
    if lost:
        # The code moved. Update CASES; never drop a case to get past this.
        raise SystemExit(f"cannot place: {lost}")

    def check(change):
        module, broken = change
        with tempfile.TemporaryDirectory() as folder:
            copy = pathlib.Path(folder) / "product"
            shutil.copytree(product, copy, ignore=shutil.ignore_patterns(".git", "docs", "__pycache__"))
            (copy / module).write_text(broken)
            run = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests/backend",
                 "-p", "test_*_restore.py"], cwd=copy, capture_output=True, text=True)
        return [line.split()[1] for line in run.stderr.splitlines() if line.startswith(("FAIL:", "ERROR:"))]

    missed = 0
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for name, noticed in zip(changes, pool.map(check, changes.values())):
            missed += not noticed
            print("noticed" if noticed else "MISSED", "-", name, noticed, flush=True)
    print("missed:", missed)
    return bool(missed)


if __name__ == "__main__":
    sys.exit(main())
