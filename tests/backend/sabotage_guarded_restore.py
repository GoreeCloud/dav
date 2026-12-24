# SPDX-License-Identifier: GPL-3.0-or-later
"""Break one safeguard at a time in a copy and check that a test notices.

Run with the Python environment of the backend tests. Not a unit test itself.
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

product = pathlib.Path(__file__).resolve().parents[2]
MODULE = "services/dav_policy/guarded_restore.py"
ATTEMPTS = "services/dav_policy/restore_attempts.py"
COLLECTION = "services/dav_policy/collection_restore.py"
CHECK = '''    decision = gate.authorize(revision=policy_revision, action="write", **who)
    if not decision.allowed:
        return '''
CASES = {
    "no If-Match": ('condition={"HTTP_IF_MATCH": preview.expected_current}', "condition={}"),
    "no If-None-Match": ('condition={"HTTP_IF_NONE_MATCH": "*"}', "condition={}"),
    "first permission check skipped": (CHECK + "_refused(decision.reason)\n", ""),
    "second permission check skipped": (
        CHECK.replace("        return ", '        still_open = not _finish(journal, attempt, "not_sent")\n'), "    if False:\n        still_open = True\n"),
    "preview not rechecked": ("already_current = recheck(journal, current)", "already_current = False"),
    "failure to keep the current version ignored": (
        '        return _refused("current_version_not_preserved")\n\n', "        safety = None\n\n"),
    "answer trusted instead of a read": (
        "    found = _state(request, _scope(attempt.account, attempt.collection) + attempt.resource)\n",
        "    found = attempt.target_revision\n"),
    "already current is written anyway": ("    if already_current:", "    if False:"),
    "other file types allowed": (
        '    if mime is None:\n        return _refused("unsupported_resource_type")\n', ""),
    "a gap in the list counts as deleted": (
        "\n            or _state(request, _scope(account, collection) + resource) != _ABSENT):", "):"),
    "no answer counts as deleted": (
        "        except Exception:\n            return None\n        return _ABSENT", "        except Exception:\n            pass\n        return _ABSENT"),
    "a restore starts although an earlier one is open": (ATTEMPTS, "            raise UnsettledAttempt()", "            pass"),
    "a restore writes without a note": (
        '        return RestoreResult("refused", "attempt_not_recorded", False, safety)\n\n', "        attempt = None\n\n"),
    "an unreadable item closes the note": (
        '        return "unconfirmed", "resource_unreadable", True',
        '        return "unconfirmed", "resource_unreadable", not _finish(journal, attempt, "differs")'),
    "anyone can settle an attempt": (
        "    if not decision.allowed:\n        return RestoreResult(\"refused\", decision.reason, attempt_id=attempt.attempt_id, attempt_open=True)\n", ""),
    "a full journal keeps a note open": (ATTEMPTS, '    if stage == "started":\n        journal._check', '    if True:\n        journal._check'),
    "a removal ignores a new edit": ("expected=200, HTTP_IF_MATCH=revision)", "expected=200)"),
    "a removal starts without permission": (
        CHECK.replace('"write"', '"delete"') + "_refused(decision.reason)\n", ""),
    "a removal goes on after permission is withdrawn": (
        CHECK.replace('"write"', '"delete"').replace(
            "        return ", '        still_open = not _finish(journal, attempt, "not_sent")\n'),
        "    if False:\n        still_open = True\n"),
    "a run closes before its items": (
        "        if any(a.run_id == attempt.attempt_id for a in still_open):", "        if False:"),
    "other restores start during a run": (
        ATTEMPTS, "(other.resource == RUN and not own_run)", "False"),
    "a run goes on after a failed item": (COLLECTION, '        if status != "restored":', "        if False:"),
    "a run starts from an old preview": (COLLECTION, "    if rebuilt != preview:", "    if False:"),
    "a run overwrites an item that changed after the preview": (
        COLLECTION, "        if (before, item.target_revision) != (step.before, step.target):", "        if False:"),
    "a run starts without every permission": (COLLECTION, "    for action in needed:", "    for action in ():"),
    "an undo touches items that changed later": (
        COLLECTION, "        elif found != item.target_revision:", "        elif False:"),
    "a run accepts an unconfirmed deletion": (
        COLLECTION, "            if name not in now and before != _ABSENT:", "            if False:"),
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
    missed = 0
    for name, (module, broken) in changes.items():
        with tempfile.TemporaryDirectory() as folder:
            copy = pathlib.Path(folder) / "product"
            shutil.copytree(product, copy, ignore=shutil.ignore_patterns(".git", "docs", "__pycache__"))
            (copy / module).write_text(broken)
            run = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests/backend",
                 "-p", "test_*_restore.py"], cwd=copy, capture_output=True, text=True)
        noticed = [line.split()[1] for line in run.stderr.splitlines() if line.startswith(("FAIL:", "ERROR:"))]
        missed += not noticed
        print("noticed" if noticed else "MISSED", "-", name, noticed, flush=True)
    print("missed:", missed)
    return bool(missed)


if __name__ == "__main__":
    sys.exit(main())
