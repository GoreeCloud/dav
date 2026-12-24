# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from services.dav_policy.device_keys import FULL, READ, DeviceKeys
from services.dav_policy.encrypted_recovery import FixturePayloadCodec
from services.dav_policy.recovery import RecoveryJournal

ANNA = dict(actor="anna", device="phone", actions=FULL)


class DeviceKeyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "journal.sqlite"
        self.codec = FixturePayloadCodec(AESGCM.generate_key(bit_length=256))
        self.journal = RecoveryJournal(self.path, codec=self.codec)
        self.keys = DeviceKeys(self.journal)
        self.key, self.password = self.keys.issue(**ANNA, now=10, expires_at=100)

    def test_right_password(self):
        self.assertEqual(self.keys.verify("anna", self.password, now=10), self.key)
        self.assertEqual(self.keys.verify("anna", self.password, now=99), self.key)

    def test_works_after_a_restart(self):
        keys = DeviceKeys(RecoveryJournal(self.path, codec=self.codec))
        self.assertEqual(keys.verify("anna", self.password, now=10), self.key)
        self.assertEqual(keys.list(), (self.key,))

    def test_wrong_passwords(self):
        other, _ = self.keys.issue(actor="anna", device="tablet", actions=READ, now=10, expires_at=100)
        last = "A" if self.password[-1] != "A" else "B"
        swapped = self.password.replace(self.key.key_id, other.key_id)
        for wrong in ("", self.password[:-1], self.password[:-1] + last, self.password + "A", swapped,
                      self.password.replace(self.key.key_id, "0" * 16), " " + self.password,
                      self.password + "\n", self.password.upper(), None, b"dav", 5):
            self.assertIsNone(self.keys.verify("anna", wrong, now=10), wrong)

    def test_belongs_to_one_person(self):
        for actor in ("ben", "Anna", "", None):
            self.assertIsNone(self.keys.verify(actor, self.password, now=10))

    def test_expires(self):
        self.assertIsNone(self.keys.verify("anna", self.password, now=100))

    def test_withdrawn_at_once_and_alone(self):
        tablet, password = self.keys.issue(actor="anna", device="tablet", actions=READ, now=10, expires_at=100)
        self.assertEqual(self.keys.revoke(self.key.key_id, now=20).revoked_at, 20)
        self.assertIsNone(self.keys.verify("anna", self.password, now=20))
        self.assertEqual(self.keys.verify("anna", password, now=20), tablet)
        # A second time changes nothing.
        self.assertEqual(self.keys.revoke(self.key.key_id, now=30).revoked_at, 20)
        with self.assertRaises(KeyError):
            self.keys.revoke("0" * 16, now=20)

    def test_one_usable_key_per_device(self):
        with self.assertRaises(ValueError):
            self.keys.issue(**ANNA, now=20, expires_at=100)
        self.keys.revoke(self.key.key_id, now=20)
        _, password = self.keys.issue(**ANNA, now=20, expires_at=100)
        self.assertNotEqual(password, self.password)
        self.assertIsNone(self.keys.verify("anna", self.password, now=20))
        # Also when the old one has only expired.
        self.keys.issue(**ANNA, now=100, expires_at=200)

    def test_password_is_not_stored(self):
        secret = self.password.rpartition("-")[2] if self.password.count("-") == 2 else self.password[21:]
        stored = b"".join(p.read_bytes() for p in self.path.parent.iterdir())
        for visible in (secret.encode(), b"anna", b"phone"):
            self.assertNotIn(visible, stored)
        self.assertNotIn(secret, repr(self.key))

    def test_changed_or_moved_rows_are_refused(self):
        other, _ = self.keys.issue(actor="ben", device="phone", actions=FULL, now=10, expires_at=100)
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT payload,digest FROM device_keys WHERE key_id=?", (other.key_id,)).fetchone()
            db.execute("UPDATE device_keys SET payload=?, digest=? WHERE key_id=?", (*row, self.key.key_id))
        with self.assertRaises(Exception):
            self.keys.verify("anna", self.password, now=10)

    def test_full_storage_refuses_new_keys_but_still_withdraws(self):
        self.journal.max_stored_bytes = self.journal.usage()["stored_payload_bytes"]
        with self.assertRaises(ValueError):
            self.keys.issue(actor="ben", device="phone", actions=FULL, now=10, expires_at=100)
        self.keys.revoke(self.key.key_id, now=20)
        self.assertIsNone(self.keys.verify("anna", self.password, now=20))

    def test_limits(self):
        for wrong in (dict(actor="a/b"), dict(actor=""), dict(device="../x"), dict(device="two words"),
                      dict(expires_at=10), dict(now=-1), dict(now=True),
                      dict(actions=frozenset()), dict(actions=["read"]), dict(actions=frozenset({"read", "share"}))):
            with self.assertRaises(ValueError):
                self.keys.issue(**(dict(actor="ben", device="phone", actions=FULL, now=10, expires_at=100) | wrong))
        with patch("services.dav_policy.device_keys.MAX_KEYS", 1), self.assertRaises(ValueError):
            self.keys.issue(actor="ben", device="phone", actions=FULL, now=10, expires_at=100)
        with self.assertRaises(ValueError):
            DeviceKeys(RecoveryJournal(self.path.with_name("plain.sqlite")))


if __name__ == "__main__":
    unittest.main()
