"""Checks that the shared UI module is exactly the recorded gc-ui revision."""
import hashlib
import json
from pathlib import Path

here = Path(__file__).parent
lock = json.loads((here / "lock.json").read_text())
module = here / "gc-ui-compose"
found = {p.relative_to(module).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
         for p in module.rglob("*") if p.is_file() and "build" not in p.relative_to(module).parts[:1]}
assert found == lock["files"], "Differs: " + ", ".join(sorted(k for k in found.keys() | lock["files"].keys() if found.get(k) != lock["files"].get(k)))
print(f"PASS {len(found)} files match {lock['repository']}@{lock['commit'][:12]}")
