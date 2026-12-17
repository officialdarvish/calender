import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
from contextlib import ExitStack
from masi import maintenance as m,ops as o,deployment as d

class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.data=self.root/"data"; self.data.mkdir()
        self.conf=self.root/"conf"; self.conf.mkdir()
        self.env=self.conf/"env";self.env.write_text("OLD")
        self.nginx=self.root/"nginx"; self.nginx.write_text("OLD NGINX")
        self.current=self.root/"current";self.current.mkdir()
        self.old={"public":"old.example.test","panel":"panel.old.example.test","port":18080,"cert":d.cert_name("old.example.test","panel.old.example.test"),"ipv6":False,"version":"1.0.0"}
        for n in ("auth.sqlite3","schedule.sqlite3"):
            with sqlite3.connect(self.data/n) as db:
                db.execute("CREATE TABLE sample (value TEXT)")
                db.execute("INSERT INTO sample VALUES ('original')")
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        for obj,key,value in [(d,"DATA",self.data),(d,"CONF",self.conf),(d,"NGINX",self.nginx),(o,"ENV",self.env),(o,"CURRENT",self.current)]:
            self.stack.enter_context(patch.object(obj,key,value))
        self.stack.enter_context(patch.object(m,"check_space"))
        self.stack.enter_context(patch.object(o,"active",return_value=True))
        self.stack.enter_context(patch.object(o,"configure_nginx"))
        self.stack.enter_context(patch.object(o,"stop"))
        self.stack.enter_context(patch.object(o,"write_env",side_effect=lambda v:self.env.write_text("NEW")))
        self.stack.enter_context(patch.object(o,"write_state"))
        self.stack.enter_context(patch.object(o,"switch"))
        self.stack.enter_context(patch.object(o,"ctl"))
        self.stack.enter_context(patch.object(o,"status"))
        self.stack.enter_context(patch.object(m,"restart_web"))
        self.stack.enter_context(patch("pwd.getpwnam",return_value=Mock(pw_uid=__import__("os").getuid(),pw_gid=__import__("os").getgid())))
    def test_migration_failure_restores_database_and_environment(self):
        def migrate(*args,**kwargs):
            if "migrate" in args:
                with sqlite3.connect(self.data/"auth.sqlite3") as db:
                    db.execute("UPDATE sample SET value='modified'")
                raise RuntimeError("migration failure")
        with patch.object(o,"app_run",side_effect=migrate):
            with self.assertRaises(RuntimeError):
                m.transaction(self.old,dict(self.old,version="1.1.0"),self.current,{})
        with sqlite3.connect(self.data/"auth.sqlite3") as db:
            self.assertEqual(db.execute("SELECT value FROM sample").fetchone()[0],"original")
        self.assertEqual(self.env.read_text(),"OLD")
        self.assertFalse((self.conf/"recovery.json").exists())
    def test_restore_data_and_integrity(self):
        restored=self.root/"restore";restored.mkdir()
        import shutil
        for p in self.data.iterdir():shutil.copy2(p,restored/p.name)
        with sqlite3.connect(restored/"auth.sqlite3") as db:db.execute("UPDATE sample SET value='restored'")
        with patch.object(o,"app_run"):
            m.transaction(self.old,self.old,self.current,{},restored)
        with sqlite3.connect(self.data/"auth.sqlite3") as db:
            self.assertEqual(db.execute("SELECT value FROM sample").fetchone()[0],"restored")
        self.assertFalse((self.conf/"recovery.json").exists())
    def test_bad_backup_and_tls_candidate(self):
        (self.data/"auth.sqlite3").write_text("not sqlite")
        with self.assertRaises(sqlite3.DatabaseError):m.integrity(self.data)
        a,b="new.example.test","panel.new.example.test"
        conf=d.nginx_config(a,b,18080,d.cert_name(a,b),maintenance=True,maintenance_hosts=[(self.old["public"],self.old["cert"])])
        self.assertIn("server_name "+self.old["public"]+";",conf)
        self.assertNotIn("return 301 https://"+a+"$request_uri;",conf.split("server_name "+self.old["public"]+";")[-1])

    def test_bsc_preflight_empty_legacy_missing_and_corrupt(self):
        path=self.data/"schedule.sqlite3"
        m.check_bsc_restore_safety(self.data,"fixture")
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE bsc_pool (address TEXT)")
        m.check_bsc_restore_safety(self.data,"fixture")
        path.unlink()
        with self.assertRaisesRegex(ValueError,"Cannot verify"):
            m.check_bsc_restore_safety(self.data,"fixture")
        self.assertFalse(path.exists())
        path.write_text("corrupt fixture")
        with self.assertRaisesRegex(ValueError,"Cannot verify"):
            m.check_bsc_restore_safety(self.data,"fixture")

    def test_bsc_preflight_reads_committed_wal_not_immutable_snapshot(self):
        from contextlib import closing
        path=self.data/"schedule.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA wal_autocheckpoint=0")
            db.execute("CREATE TABLE bsc_pool (address TEXT)")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            db.execute("INSERT INTO bsc_pool VALUES ('fixture only')")
            db.commit()
            self.assertGreater((self.data/"schedule.sqlite3-wal").stat().st_size,0)
            with self.assertRaisesRegex(RuntimeError,"ledger present"):
                m.check_bsc_restore_safety(self.data,"fixture")

    def restore_cli_fixture(self):
        import hashlib,shutil,tarfile
        from contextlib import nullcontext
        from masi import backup_worker
        source=self.root/"backup-source";source.mkdir()
        (self.data/"acme").mkdir()
        shutil.copytree(self.data,source/"data",ignore=shutil.ignore_patterns("acme"))
        bundle=source/"bundle.tar.gz";bundle.write_text("fixture only")
        self.old["sha256"]=hashlib.sha256(bundle.read_bytes()).hexdigest()
        (source/"state.json").write_text(json.dumps(self.old))
        (source/"env").write_text("MASI_SECRET_KEY="+("x"*64)+"\n")
        backup_dir=self.root/"backups";backup_dir.mkdir()
        archive=self.root/"encrypted-fixture"
        for obj,key,replacement in ((d,"BACKUPS",backup_dir),(o,"lock",lambda:nullcontext()),
                (o,"root",lambda:None),(m,"require_active",lambda:self.old)):
            self.stack.enter_context(patch.object(obj,key,replacement))
        def fake_decrypt(path,plain,*args):
            shutil.copyfile(path,plain)
            return "legacy"
        self.stack.enter_context(patch.object(o,"decrypt_backup",side_effect=fake_decrypt))
        self.stack.enter_context(patch.object(m.getpass,"getpass",return_value="fixture"))
        prompt=self.stack.enter_context(patch("builtins.input",return_value="RESTORE MASI ENGLISH"))
        stage=self.stack.enter_context(patch.object(o,"stage",return_value=(self.current,self.old["version"])))
        backup=self.stack.enter_context(patch.object(o,"backup_locked"))
        self.stack.enter_context(patch.object(o,"backup_password",return_value="fixture"))
        pause=self.stack.enter_context(patch.object(backup_worker,"pause_for_restore"))
        def run():
            from contextlib import redirect_stderr,redirect_stdout
            from io import StringIO
            with tarfile.open(archive,"w:gz") as t:
                t.add(source,arcname="restore-fixture")
            stderr=StringIO()
            with redirect_stderr(stderr),redirect_stdout(StringIO()):
                code=o.main(["restore",str(archive),"--sha256",hashlib.sha256(archive.read_bytes()).hexdigest()])
            return code,stderr.getvalue()
        return source,run,prompt,stage,backup,pause

    def test_restore_cli_refuses_either_ledger_before_staging_or_prompt(self):
        source,run,prompt,stage,backup,pause=self.restore_cli_fixture()
        for data,label in ((self.data,"live database"),(source/"data","backup database")):
            with self.subTest(data=data),sqlite3.connect(data/"schedule.sqlite3") as db:
                db.execute("CREATE TABLE bsc_pool (address TEXT)")
                db.execute("INSERT INTO bsc_pool VALUES ('fixture only')")
                db.commit()
                code,message=run()
                self.assertEqual(code,1)
                self.assertIn(label,message)
                self.assertIn("offline reconciliation",message)
                db.execute("DROP TABLE bsc_pool")
                db.commit()
        for mock in (prompt,stage,backup,pause,o.stop,o.configure_nginx):
            mock.assert_not_called()

    def test_restore_cli_late_ledger_never_replaces_data_or_pauses_backup(self):
        _source,run,prompt,stage,backup,pause=self.restore_cli_fixture()
        def allocate_during_quiesce():
            with sqlite3.connect(self.data/"schedule.sqlite3") as db:
                db.execute("CREATE TABLE IF NOT EXISTS bsc_pool (address TEXT)")
                db.execute("INSERT INTO bsc_pool SELECT 'fixture only' WHERE NOT EXISTS (SELECT 1 FROM bsc_pool)")
        o.stop.side_effect=allocate_during_quiesce
        with patch.object(m,"replace_data") as replace:
            code,message=run()
        self.assertEqual(code,1)
        self.assertIn("quiesced live snapshot",message)
        for mock in (prompt,stage,backup,m.restart_web):
            mock.assert_called_once()
        pause.assert_not_called()
        replace.assert_not_called()
        self.assertEqual(self.env.read_text(),"OLD")
        self.assertFalse((self.conf/"recovery.json").exists())
        with sqlite3.connect(self.data/"schedule.sqlite3") as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM bsc_pool").fetchone(),(1,))

    def test_restore_cli_refuses_missing_or_corrupt_live_or_archive_schedule(self):
        source,run,prompt,stage,backup,pause=self.restore_cli_fixture()
        for data in (self.data,source/"data"):
            path=data/"schedule.sqlite3"
            valid=path.read_bytes()
            for corrupt in (False,True):
                with self.subTest(data=data,corrupt=corrupt):
                    path.unlink()
                    if corrupt:
                        path.write_text("invalid SQLite fixture")
                    code,message=run()
                    self.assertEqual(code,1)
                    self.assertRegex(message,"Cannot verify|missing backup database")
                    path.write_bytes(valid)
        for mock in (prompt,stage,backup,pause,o.stop,o.configure_nginx):
            mock.assert_not_called()
