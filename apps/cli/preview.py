# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline synthetic snapshot preview; no execution of planned changes."""
import argparse
import json
from dataclasses import asdict
from pathlib import Path
from services.dav_policy.snapshots import (
    MAX_INPUT_BYTES, parse_document, preview_document
)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="JSON with three complete scoped snapshots")
    parser.add_argument("--max-deletions", type=int, default=0)
    args = parser.parse_args()
    try:
        with args.snapshot.open("rb") as handle:
            data = parse_document(handle.read(MAX_INPUT_BYTES + 1))
        plan = preview_document(data, max_deletions=args.max_deletions)
    except (OSError, ValueError):
        # Avoid echoing input values, filenames, or untrusted exception messages.
        parser.exit(3, "Invalid or incomplete snapshot input; no changes applied.\n")
    print(json.dumps(asdict(plan), sort_keys=True))
    return 2 if plan.blocked else 0

if __name__ == "__main__":
    raise SystemExit(main())
