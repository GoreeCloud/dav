# SPDX-License-Identifier: GPL-3.0-or-later
"""Emit a content-free summary of an offline synthetic snapshot preview."""
import argparse
import json
from pathlib import Path
from services.dav_policy.snapshots import MAX_INPUT_BYTES, parse_document
from services.dav_policy.observatory import summarize

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--max-deletions", type=int, default=0)
    args = parser.parse_args()
    try:
        with args.snapshot.open("rb") as handle:
            doc = parse_document(handle.read(MAX_INPUT_BYTES + 1))
        result = summarize(doc, max_deletions=args.max_deletions)
    except (OSError, ValueError):
        parser.exit(3, "Invalid or incomplete snapshot input; no changes applied.\n")
    print(json.dumps(result, sort_keys=True))
    return 2 if result["status"] == "blocked" else 0

if __name__ == "__main__":
    raise SystemExit(main())
