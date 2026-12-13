import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from masi.backup import snapshot

class TestBackup(unittest.TestCase):
    def test_wal_snapshot_and_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'source.db'
            target=Path(directory)/'backup.db'
            restored=Path(directory)/'restored.db'
            db=sqlite3.connect(source)
            try:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('CREATE TABLE bookings(id INTEGER PRIMARY KEY, label TEXT)')
                db.execute("INSERT INTO bookings VALUES(1,'first')")
                db.commit()
                db.execute("INSERT INTO bookings VALUES(2,'uncommitted')")
                report=snapshot(source,target)
                self.assertEqual(report['sha256'],hashlib.sha256(target.read_bytes()).hexdigest())
                self.assertEqual(report['bytes'],target.stat().st_size)
                self.assertEqual(target.stat().st_mode & 0o777,0o600)
                snapshot(target,restored)
                with sqlite3.connect(restored) as copy:
                    self.assertEqual(copy.execute('SELECT * FROM bookings').fetchall(),[(1,'first')])
                with self.assertRaises(FileExistsError): snapshot(source,target)
                with self.assertRaises(ValueError): snapshot(source,source)
            finally:
                db.close()

if __name__=='__main__': unittest.main()
