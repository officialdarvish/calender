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

class PackageTests(unittest.TestCase):
    def test_manifest_offline_secrets_and_integrity(self):
        import json,tarfile
        from masi import backup as b
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"live";source.mkdir()
            for name in ("auth.sqlite3","schedule.sqlite3"):
                with sqlite3.connect(source/name) as db:
                    db.execute("CREATE TABLE sample(value TEXT)")
                    db.execute("INSERT INTO sample VALUES ('fixture')")
            (source/"uploads").mkdir();(source/"uploads"/"one.txt").write_text("fixture upload")
            content=root/"snapshot";content.mkdir()
            data=content/"data";data.mkdir()
            (source/"smtp-panel.gcm").write_text("sealed SMTP fixture")
            schemas=b.copy_snapshot(source,data)
            self.assertFalse((data/"smtp-panel.gcm").exists())
            bundle=content/"bundle.tar.gz"
            with tarfile.open(bundle,"w:gz",pax_headers={"comment":"a"*40}) as tar:
                tar.add(source/"uploads"/"one.txt",arcname="fixture/file")
            state={"version":"0.1.5","sha256":b.digest(bundle)}
            (content/"state.json").write_text(json.dumps(state))
            secret="fixture-only-"+"a"*60
            env={"MASI_SECRET_KEY":secret,"MASI_SMTP_PASSWORD":"fixture-credential","MASI_TELEGRAM_TOKEN":"fixture-token","MASI_BOOKING_LEAD":"tomorrow","MASI_TON_TESTNET_ENABLED":"1","MASI_FUTURE_SECRET":"future-secret"}
            manifest=b.build_manifest(content,state,env,schemas,"2026-01-01T00:00:00+00:00")
            self.assertEqual(b.verify_manifest(content),manifest)
            self.assertEqual(manifest["source_commit"],"a"*40)
            serialized=(content/"env.json").read_text()+(content/"manifest.json").read_text()
            for v in (secret,"fixture-credential","fixture-token","future-secret"):
                self.assertNotIn(v,serialized)
            self.assertEqual(b.restored_values(content,env)["MASI_SECRET_KEY"],secret)
            self.assertEqual(b.restored_values(content,env)["MASI_TON_TESTNET_ENABLED"],"0")
            with self.assertRaises(ValueError):b.restored_values(content,{**env,"MASI_SECRET_KEY":"wrong-key"})
            with self.assertRaises(ValueError):b.restored_values(content,{})
            (data/"uploads"/"one.txt").write_text("corrupted")
            with self.assertRaises(ValueError):b.verify_manifest(content)
    def test_chunk_missing_reordered_corrupt_and_reassembled(self):
        import json
        from masi import backup as b
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);archive=root/"archive.gpg";archive.write_bytes(b"0123456789"*10)
            parts=root/"parts";parts.mkdir()
            manifest=b.split_archive(archive,parts,chunk_bytes=17)
            out=root/"joined.gpg"
            b.join_archive(parts,out);self.assertEqual(out.read_bytes(),archive.read_bytes())
            with self.assertRaises(FileExistsError):b.join_archive(parts,out)
            self.assertEqual(out.read_bytes(),archive.read_bytes());out.unlink()
            p=parts/"part-0001.bin";original=p.read_bytes();p.unlink()
            with self.assertRaises(ValueError):b.join_archive(parts,out)
            p.write_bytes(b"x"*len(original))
            with self.assertRaises(ValueError):b.join_archive(parts,out)
            self.assertFalse(out.exists());p.write_bytes(original)
            bad=dict(manifest,parts=list(reversed(manifest["parts"])))
            (parts/"parts.json").write_text(json.dumps(bad))
            with self.assertRaises(ValueError):b.join_archive(parts,out)

if __name__=='__main__': unittest.main()

