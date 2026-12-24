# SPDX-License-Identifier: GPL-3.0-or-later
from dataclasses import replace
import unittest
from services.dav_policy.privacy import Grant, CollectionPolicy, evaluate, MAX_GRANTS

class CollectionPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.grant=Grant("member","phone",frozenset({"read","write"}),100)
        self.policy=CollectionPolicy("owner","calendar","v1",(self.grant,))
        self.request=dict(account="owner",collection="calendar",revision="v1",
                          actor="member",device="phone",action="read",now=99)
    def check(self,**changes):
        return evaluate(self.policy,**(self.request|changes))
    def test_explicit_read_write(self):
        self.assertTrue(self.check().allowed)
        self.assertTrue(self.check(action="write").allowed)
    def test_no_implicit_sensitive_permissions(self):
        for action in ("delete","export","recover","share"):
            self.assertEqual(self.check(action=action).reason,"action_not_granted")
    def test_unknown_actor_and_device(self):
        self.assertEqual(self.check(actor="other").reason,"no_grant")
        self.assertEqual(self.check(device="other").reason,"no_grant")
    def test_scope_boundaries(self):
        self.assertEqual(self.check(account="other").reason,"scope_mismatch")
        self.assertEqual(self.check(collection="other").reason,"scope_mismatch")
    def test_expiry_boundary(self):
        self.assertEqual(self.check(now=100).reason,"expired")
        self.assertEqual(self.check(now=101).reason,"expired")
    def test_revocation(self):
        self.policy=replace(self.policy,grants=(replace(self.grant,revoked=True),))
        self.assertEqual(self.check().reason,"revoked")
    def test_stale_policy(self):
        self.policy=replace(self.policy,revision="v2")
        self.assertEqual(self.check().reason,"stale_policy")
    def test_no_implicit_owner_grant(self):
        self.assertEqual(self.check(actor="owner").reason,"no_grant")
    def test_empty_policy_denies(self):
        self.policy=replace(self.policy,grants=())
        self.assertEqual(self.check().reason,"no_grant")
    def test_duplicate_grants_rejected(self):
        self.policy=replace(self.policy,grants=(self.grant,replace(self.grant,revoked=True)))
        with self.assertRaises(ValueError): self.check()
    def test_invalid_inputs(self):
        for changes in ({"now":True},{"now":-1},{"action":"admin"},{"actor":""}):
            with self.assertRaises(ValueError): self.check(**changes)
    def test_invalid_grant(self):
        self.policy=replace(self.policy,grants=(replace(self.grant,actions=frozenset({"*"})),))
        with self.assertRaises(ValueError): self.check()
    def test_grant_bound(self):
        self.policy=replace(self.policy,grants=tuple(replace(self.grant,actor=str(i)) for i in range(MAX_GRANTS+1)))
        with self.assertRaises(ValueError): self.check()
    def test_explicit_export_separate_from_read(self):
        self.policy=replace(self.policy,grants=(replace(self.grant,actions=frozenset({"export"})),))
        self.assertTrue(self.check(action="export").allowed)
        self.assertFalse(self.check().allowed)
