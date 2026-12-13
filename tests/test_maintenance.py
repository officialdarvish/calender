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
