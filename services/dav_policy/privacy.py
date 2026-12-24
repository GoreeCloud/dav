# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure synthetic collection policy evaluator.

No authentication, grant issuance, database or live DAV access. All actor,
device, scope and time inputs must come from a qualified trusted adapter
before this evaluator can be used for production enforcement.
"""
from dataclasses import dataclass
from .snapshots import _identifier

ACTIONS = frozenset({"read", "write", "delete", "export", "recover", "share"})
MAX_GRANTS = 256
# A grant for this "device" is for the person. No real device has this name.
PERSON = "_person"

@dataclass(frozen=True)
class Grant:
    actor: str
    device: str
    actions: frozenset[str]
    expires_at: int
    revoked: bool = False

@dataclass(frozen=True)
class CollectionPolicy:
    account: str
    collection: str
    revision: str
    grants: tuple[Grant, ...]

@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str

def _validate(policy):
    if not isinstance(policy, CollectionPolicy):
        raise ValueError("invalid fixture policy")
    for value in (policy.account, policy.collection, policy.revision):
        _identifier(value)
    if type(policy.grants) is not tuple or len(policy.grants) > MAX_GRANTS:
        raise ValueError("invalid grant set")
    seen = set()
    for grant in policy.grants:
        if not isinstance(grant, Grant):
            raise ValueError("invalid grant")
        key = (_identifier(grant.actor), _identifier(grant.device))
        if key in seen:
            raise ValueError("ambiguous grant")
        seen.add(key)
        if (type(grant.actions) is not frozenset or not grant.actions
                or not grant.actions <= ACTIONS
                or type(grant.expires_at) is not int or grant.expires_at < 0
                or type(grant.revoked) is not bool):
            raise ValueError("invalid grant")

def evaluate(policy: CollectionPolicy, *, account: str, collection: str,
             revision: str, actor: str, device: str, action: str,
             now: int) -> Decision:
    """Default deny; explicit, scope-bound, device-bound, expiring grants.

    No implicit owner/admin permission or action inheritance. A stale policy
    revision cannot be accepted. Returned reasons contain no identifiers.
    """
    _validate(policy)
    for value in (account, collection, revision, actor, device):
        _identifier(value)
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError("invalid action")
    if type(now) is not int or now < 0:
        raise ValueError("invalid fixture time")
    if (account, collection) != (policy.account, policy.collection):
        return Decision(False, "scope_mismatch")
    if revision != policy.revision:
        return Decision(False, "stale_policy")
    for grant in policy.grants:
        if (grant.actor, grant.device) != (actor, device):
            continue
        if grant.revoked:
            return Decision(False, "revoked")
        if now >= grant.expires_at:
            return Decision(False, "expired")
        if action not in grant.actions:
            return Decision(False, "action_not_granted")
        return Decision(True, "explicit_grant")
    return Decision(False, "no_grant")
