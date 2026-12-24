# SPDX-License-Identifier: GPL-3.0-or-later
import sqlite3
import tempfile
import unittest
from pathlib import Path
from services.dav_policy.recovery import RecoveryJournal, Revision, MAX_PAYLOAD, MAX_BATCH

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"fixture.sqlite"
        self.journal = RecoveryJournal(self.path)
    def test_reopen_preserves_variants(self):
        self.journal.record("a","c",[Revision("r","base",b"base"), Revision("r","local",b"local"), Revision("r","remote",b"remote")])
        reopened = RecoveryJournal(self.path)
        for v in ("base","local","remote"):
            self.assertEqual(reopened.recover("a","c","r",v),v.encode())
    def test_scope(self):
        self.journal.record("a","c",[Revision("r","v",b"x")])
        for a,c in (("b","c"),("a","d")):
            with self.assertRaises(KeyError): self.journal.recover(a,c,"r","v")
    def test_idempotent(self):
        r=Revision("r","v",b"x")
        self.journal.record("a","c",[r,r])
        self.journal.record("a","c",[r])
        self.assertEqual(self.journal.recover("a","c","r","v"),b"x")
    def test_atomic_collision(self):
        self.journal.record("a","c",[Revision("r","v",b"x")])
        with self.assertRaises(ValueError):
            self.journal.record("a","c",[Revision("new","v",b"y"),Revision("r","v",b"z")])
        with self.assertRaises(KeyError): self.journal.recover("a","c","new","v")
        self.assertEqual(self.journal.recover("a","c","r","v"),b"x")
    def test_size_limit(self):
        with self.assertRaises(ValueError):
            self.journal.record("a","c",[Revision("r","v",b"x"*(MAX_PAYLOAD+1))])
    def test_batch_limit(self):
        with self.assertRaises(ValueError):
            self.journal.record("a","c",[Revision("r",str(i),b"x") for i in range(MAX_BATCH+1)])
    def test_empty_batch(self):
        with self.assertRaises(ValueError): self.journal.record("a","c",[])
    def test_private_permissions(self):
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError): RecoveryJournal(self.path)
    def test_symlink_rejected(self):
        alias=self.path.parent/"alias"
        alias.symlink_to(self.path)
        with self.assertRaises(ValueError): RecoveryJournal(alias)
    def test_corruption_detected(self):
        self.journal.record("a","c",[Revision("r","v",b"x")])
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE revisions SET payload=?", (b"y",))
        with self.assertRaises(ValueError): self.journal.recover("a","c","r","v")
