# SPDX-License-Identifier: GPL-3.0-or-later
"""Fail-closed boundary for a single trusted synthetic fixture operator.

This is deliberately not an authentication service, durable outage latch,
or authorization-and-mutation transaction. Every decision is point-in-time.
Only qualified callers may provide actor, device, scope, revision and time.
"""
from threading import RLock
from contextlib import closing
from .snapshots import Snapshot, _identifier
from .portability import MAX_EXPORT_RESOURCES, _export_in

from .family_spaces import FamilyPolicyStore
from .privacy import PERSON, Decision, evaluate

class FixturePolicyGate:
    """No positive-decision caching; quarantine on uncertain policy state."""

    def __init__(self, store: FamilyPolicyStore):
        if not isinstance(store, FamilyPolicyStore):
            raise ValueError("fixture policy store required")
        self._store = store
        self._lock = RLock()
        self._suspended = False

    @property
    def suspended(self) -> bool:
        with self._lock:
            return self._suspended

    def authorize(self, *, account, collection, revision, actor, device, action, now):
        with self._lock:
            if self._suspended:
                return Decision(False, "policy_gate_suspended")
            try:
                policy = self._store.current(account, collection, require_clear=True)
            except KeyError:
                # Missing scope is never an implicit permission.
                return Decision(False, "policy_unavailable")
            except Exception:
                # An uncertain policy source cannot authorize future operations.
                # No raw exception, scope or identifier leaves this boundary.
                self._suspended = True
                return Decision(False, "policy_unavailable")
            try:
                return evaluate(policy, account=account, collection=collection,
                                revision=revision, actor=actor, device=device,
                                action=action, now=now)
            except (ValueError, TypeError, OverflowError):
                return Decision(False, "invalid_policy_request")

    def allowed(self, *, account, collection, actor, device, limit, now):
        """Every action that the current policy allows, for one request.

        The person needs a permission, and a device never has more than its
        person or its key (limit). A permission for that very device, also one
        that ended or was withdrawn, narrows this further.

        An unclear state refuses this request only. It does not suspend the
        gate, because a busy database must not lock out a whole family.
        """
        if self.suspended:
            return frozenset()
        try:
            policy = self._store.current(account, collection, require_clear=True)
            names = [PERSON] + [device] * any((g.actor, g.device) == (actor, device) for g in policy.grants)
            return frozenset(action for action in limit if all(evaluate(
                policy, account=account, collection=collection, revision=policy.revision,
                actor=actor, device=name, action=action, now=now).allowed for name in names))
        except Exception:
            return frozenset()

    def collections(self):
        """Every place that has permissions. An unclear state shows none, for this request only."""
        if self.suspended:
            return []
        try:
            return self._store.collections()
        except Exception:
            return []

    def people(self, account, collection):
        """Everybody with a permission here, also one that ended. allowed() says what it is worth now."""
        try:
            return {grant.actor for grant in self._store.current(account, collection, require_clear=True).grants}
        except Exception:
            return set()

    def revoke(self, *, account, collection, expected_revision, actor, device):
        """Trusted fixture operator only; failure suspends this entire gate.

        True means the local revocation transaction returned successfully.
        False never means a revocation was persisted. No automatic re-enable.
        """
        with self._lock:
            if self._suspended:
                return False
            try:
                self._store.stage_revocation(account, collection, expected_revision, actor, device)
                self._store.finish_revocation(account, collection, requested=(expected_revision, actor, device))
            except Exception:
                self._suspended = True
                return False
            return True

    def recover_revision(self, *, account, collection, policy_revision,
                         actor, device, resource, resource_revision, now):
        """Return a decision and synthetic bytes from one local DB snapshot.

        Recovery requires an explicit recover grant, never just read access.
        This is not a live DAV resource operation or authenticated API.
        """
        with self._lock:
            if self._suspended:
                return Decision(False, "policy_gate_suspended"), None
            try:
                for value in (account, collection, policy_revision, actor, device,
                              resource, resource_revision):
                    _identifier(value)
                if type(now) is not int or now < 0:
                    raise ValueError("invalid fixture time")
            except ValueError:
                return Decision(False, "invalid_policy_request"), None
            try:
                with closing(self._store.journal._connect()) as db:
                    db.execute("BEGIN")
                    try:
                        policy = self._store._current_in(db, account, collection, require_clear=True)
                    except KeyError:
                        return Decision(False, "policy_unavailable"), None
                    decision = evaluate(policy, account=account, collection=collection,
                                        revision=policy_revision, actor=actor, device=device,
                                        action="recover", now=now)
                    if not decision.allowed:
                        return decision, None
                    try:
                        payload = self._store.journal._recover_in(
                            db, account, collection, resource, resource_revision)
                    except KeyError:
                        return Decision(False, "revision_unavailable"), None
                    return decision, payload
            except Exception:
                self._suspended = True
                return Decision(False, "policy_or_revision_unavailable"), None


    def export_collection(self, *, document, policy_revision, actor, device, now):
        """Return an explicit export decision and a bounded synthetic archive.

        Policy and payloads share a database read snapshot. This is not
        authenticated identity, a durable authorization lease, or permission
        to export real personal data. Returned archive bytes are plaintext.
        """
        with self._lock:
            if self._suspended:
                return Decision(False, "policy_gate_suspended"), None
            try:
                snapshot = Snapshot.parse(document)
                for value in (policy_revision, actor, device):
                    _identifier(value)
                if (type(now) is not int or now < 0
                        or len(snapshot.resources) > MAX_EXPORT_RESOURCES):
                    raise ValueError("invalid fixture export request")
            except (ValueError, TypeError, OverflowError):
                return Decision(False, "invalid_policy_request"), None
            try:
                with closing(self._store.journal._connect()) as db:
                    db.execute("BEGIN")
                    try:
                        policy = self._store._current_in(
                            db, snapshot.account, snapshot.collection, require_clear=True)
                    except KeyError:
                        return Decision(False, "policy_unavailable"), None
                    decision = evaluate(policy, account=snapshot.account,
                                        collection=snapshot.collection,
                                        revision=policy_revision, actor=actor,
                                        device=device, action="export", now=now)
                    if not decision.allowed:
                        return decision, None
                    try:
                        archive = _export_in(self._store.journal, db, snapshot)
                    except KeyError:
                        return Decision(False, "revision_unavailable"), None
                    return decision, archive
            except Exception:
                self._suspended = True
                return Decision(False, "policy_or_export_unavailable"), None
