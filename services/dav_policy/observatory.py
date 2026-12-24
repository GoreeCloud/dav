# SPDX-License-Identifier: GPL-3.0-or-later
"""Content-free diagnostics for synthetic, complete snapshot previews.

This reports only the supplied preview's proposed work, not live sync health.
No resource identifiers, revision values, account names or content are emitted.
"""
from .snapshots import preview_document

_ACTIONS = ("create_local", "create_remote", "update_local", "update_remote",
            "delete_local", "delete_remote", "conflict")

def summarize(document: dict, *, max_deletions: int = 0) -> dict:
    result = preview_document(document, max_deletions=max_deletions)
    counts = dict.fromkeys(_ACTIONS, 0)
    for change in result.changes:
        counts[change.action] += 1
    return {
        "schema_version": 1,
        "source": "synthetic_snapshot_preview",
        "status": "blocked" if result.blocked else ("pending" if result.changes else "unchanged"),
        "blocked_reason": result.reason,
        "proposed_changes": len(result.changes),
        "proposed_deletions": counts["delete_local"] + counts["delete_remote"],
        "conflicts": counts["conflict"],
        "action_counts": counts,
        "applied_changes": 0,
    }
