# SPDX-License-Identifier: GPL-3.0-or-later
"""Append-only collection policy history for trusted synthetic fixture operators.

Not an identity authority or an authenticated sharing API. No live grants,
network access, or DAV mutations. Read current policy before evaluating.
"""
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import json

from .encrypted_recovery import FixturePayloadCodec
from .privacy import CollectionPolicy, Grant, _validate
from .recovery import RecoveryJournal, MAX_RECORDS, MAX_PAYLOAD
from .snapshots import _identifier


class FamilyPolicyStore:
    def __init__(self, journal: RecoveryJournal):
        if not isinstance(journal.codec, FixturePayloadCodec):
            raise ValueError("encrypted fixture journal required")
        self.journal = journal

    @staticmethod
    def _scope(account, collection):
        return _identifier(account), _identifier(collection)

    def _load(self, db, scope):
        row = db.execute(
            "SELECT version,payload,digest FROM family_policies "
            "WHERE account=? AND collection=? ORDER BY version DESC LIMIT 1", scope
        ).fetchone()
        if row is None:
            raise KeyError("collection policy unavailable")
        version, stored, digest = row
        raw = self.journal._decode(("family-policy", *scope, str(version)), stored, digest)
        records = json.loads(raw)
        if not isinstance(records, list):
            raise ValueError("invalid stored grant set")
        grants = tuple(Grant(g["actor"], g["device"], frozenset(g["actions"]),
                             g["expires_at"], g["revoked"]) for g in records)
        policy = CollectionPolicy(*scope, str(version), grants)
        _validate(policy)
        active = sum(not g.revoked for g in grants)
        reserve = db.execute("SELECT reserved_bytes,reserved_slots FROM family_revocation_reserve WHERE account=? AND collection=?", scope).fetchone()
        if reserve != (active * len(stored), active):
            raise ValueError("fixture policy reservation missing or inconsistent; explicit migration required")
        return policy

    def _append(self, db, policy, *, revoking=False):
        _validate(policy)
        records = [{"actor": g.actor, "device": g.device, "actions": sorted(g.actions),
                    "expires_at": g.expires_at, "revoked": g.revoked} for g in policy.grants]
        raw = json.dumps(records, sort_keys=True, ensure_ascii=True,
                         separators=(",", ":")).encode("ascii")
        if len(raw) > MAX_PAYLOAD:
            raise ValueError("fixture policy payload too large")
        scope = policy.account, policy.collection
        stored = self.journal.codec.seal(("family-policy", *scope, policy.revision), raw)
        active = sum(not g.revoked for g in policy.grants)
        next_bytes, next_slots = active * len(stored), active
        prior = db.execute("SELECT reserved_bytes,reserved_slots FROM family_revocation_reserve WHERE account=? AND collection=?", scope).fetchone()
        prior_bytes, prior_slots = prior or (0, 0)
        reserved_bytes = self.journal._reserved_bytes(db)
        reserved_slots = db.execute("SELECT coalesce(sum(reserved_slots),0) FROM family_revocation_reserve").fetchone()[0]
        used = self.journal._stored_bytes(db)
        count = db.execute("SELECT count(*) FROM family_policies").fetchone()[0]
        before = used + reserved_bytes
        after = before - prior_bytes + len(stored) + next_bytes
        if revoking:
            # Spending a pre-existing reservation cannot expand the logical budget,
            # even when a trusted operator lowered the configured limit.
            if prior is None or next_slots != prior_slots - 1 or after > before:
                raise ValueError("fixture revocation reservation insufficient")
        elif after > self.journal.max_stored_bytes:
            raise ValueError("fixture storage limit reached")
        if count + 1 + reserved_slots - prior_slots + next_slots > MAX_RECORDS:
            raise ValueError("fixture policy history capacity reached")
        db.execute("INSERT INTO family_policies VALUES (?,?,?,?,?)",
                   (*scope, int(policy.revision), stored, sha256(stored).hexdigest()))
        db.execute("INSERT INTO family_revocation_reserve VALUES (?,?,?,?) "
                   "ON CONFLICT(account,collection) DO UPDATE SET "
                   "reserved_bytes=excluded.reserved_bytes,reserved_slots=excluded.reserved_slots",
                   (*scope, next_bytes, next_slots))
        return policy

    def create(self, account, collection):
        scope = self._scope(account, collection)
        with closing(self.journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM family_policies WHERE account=? AND collection=?", scope).fetchone():
                raise ValueError("collection policy already exists")
            return self._append(db, CollectionPolicy(*scope, "1", ()))

    @staticmethod
    def _pending(db, scope):
        return db.execute("SELECT payload,digest FROM family_pending_revocations WHERE account=? AND collection=?", scope).fetchone()

    def _current_in(self, db, account, collection, *, require_clear=False):
        scope = self._scope(account, collection)
        if require_clear and self._pending(db, scope) is not None:
            raise ValueError("pending fixture revocation")
        return self._load(db, scope)

    def collections(self):
        """Every collection with a policy, as (account, collection). Says nothing about who may use it."""
        with closing(self.journal._connect()) as db:
            return db.execute("SELECT DISTINCT account,collection FROM family_policies ORDER BY account,collection").fetchall()

    def current(self, account, collection, *, require_clear=False):
        with closing(self.journal._connect()) as db:
            db.execute("BEGIN")
            return self._current_in(db, account, collection, require_clear=require_clear)

    def _transition(self, account, collection, expected_revision, transform, *, revoking=False):
        scope = self._scope(account, collection)
        _identifier(expected_revision)
        with closing(self.journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self._pending(db, scope) is not None:
                raise ValueError("pending fixture revocation requires reconciliation")
            prior = self._load(db, scope)
            if prior.revision != expected_revision:
                raise ValueError("stale collection policy")
            grants = transform(prior.grants)
            return self._append(db, replace(prior, revision=str(int(prior.revision)+1), grants=grants), revoking=revoking)

    def add_grant(self, account, collection, expected_revision, grant: Grant):
        if not isinstance(grant, Grant) or grant.revoked is not False:
            raise ValueError("invalid new grant")
        def change(grants):
            if any((g.actor,g.device)==(grant.actor,grant.device) for g in grants):
                raise ValueError("fixture grant already exists")
            return grants+(grant,)
        return self._transition(account, collection, expected_revision, change)

    def set_grant(self, account, collection, expected_revision, grant: Grant):
        """Give a permission, in place of an earlier one for the same device.

        The earlier one stays in the history of the policy.
        """
        if not isinstance(grant, Grant) or grant.revoked is not False:
            raise ValueError("invalid new grant")
        def change(grants):
            return tuple(g for g in grants if (g.actor, g.device) != (grant.actor, grant.device)) + (grant,)
        return self._transition(account, collection, expected_revision, change)

    def revoke_grant(self, account, collection, expected_revision, actor, device):
        key = _identifier(actor), _identifier(device)
        def change(grants):
            matches = [g for g in grants if (g.actor,g.device)==key]
            if len(matches)!=1 or matches[0].revoked:
                raise ValueError("active fixture grant unavailable")
            return tuple(replace(g,revoked=True) if (g.actor,g.device)==key else g for g in grants)
        return self._transition(account, collection, expected_revision, change, revoking=True)

    def stage_revocation(self, account, collection, expected_revision, actor, device):
        """Persist a scoped deny intent before attempting the policy mutation."""
        scope = self._scope(account, collection)
        values = [_identifier(v) for v in (expected_revision, actor, device)]
        raw = json.dumps(values, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        aad = ("family-pending-revocation", *scope)
        with closing(self.journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = self._pending(db, scope)
            if existing is not None:
                if self.journal._decode(aad, *existing) != raw:
                    raise ValueError("different fixture revocation pending")
                return
            policy = self._load(db, scope)
            if policy.revision != expected_revision:
                raise ValueError("stale collection policy")
            if not any((g.actor, g.device) == (actor, device) and not g.revoked for g in policy.grants):
                raise ValueError("active fixture grant unavailable")
            stored = self.journal.codec.seal(aad, raw)
            db.execute("INSERT INTO family_pending_revocations VALUES (?,?,?,?)",
                       (*scope, stored, sha256(stored).hexdigest()))

    def finish_revocation(self, account, collection, *, requested=None):
        """Explicit fixture reconciliation; never clear an unfulfilled intent."""
        scope = self._scope(account, collection)
        with closing(self.journal._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pending = self._pending(db, scope)
            if pending is None:
                raise KeyError("pending fixture revocation unavailable")
            expected, actor, device = json.loads(self.journal._decode(
                ("family-pending-revocation", *scope), *pending))
            if requested is not None and tuple(requested) != (expected, actor, device):
                raise ValueError("pending fixture revocation does not match request")
            policy = self._load(db, scope)
            if policy.revision != expected:
                raise ValueError("stale pending fixture revocation")
            key = (actor, device)
            if not any((g.actor, g.device) == key and not g.revoked for g in policy.grants):
                raise ValueError("active fixture grant unavailable")
            grants = tuple(replace(g, revoked=True) if (g.actor, g.device) == key else g
                           for g in policy.grants)
            result = self._append(db, replace(policy, revision=str(int(expected)+1),
                                              grants=grants), revoking=True)
            db.execute("DELETE FROM family_pending_revocations WHERE account=? AND collection=?", scope)
            return result
