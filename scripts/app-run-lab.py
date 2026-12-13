"""Native runuser, virtualenv and Django migration smoke test in an isolated CI directory."""
import os
import pwd
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from masi import ops

def main():
    if os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted" or os.geteuid()!=0:
        raise RuntimeError("disposable GitHub-hosted root runner required")
    source=Path(__file__).resolve().parents[1]
    account=pwd.getpwnam("nobody")
    with tempfile.TemporaryDirectory(prefix="masi-app-run-") as tmp:
        root=Path(tmp);root.chmod(0o755)
        dest=root/"release";dest.mkdir()
        shutil.copytree(source/"masi",dest/"masi",ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("manage.py","requirements.txt"):
            shutil.copyfile(source/name,dest/name)
        data=root/"data";data.mkdir(mode=0o700)
        os.chown(data,account.pw_uid,account.pw_gid)
        # Build native dependencies using the same interpreter as the installer.
        os.chown(dest,account.pw_uid,account.pw_gid)
        with patch.object(ops,"USER","nobody"):
            ops.run(ops.runuser_path(),"-u","nobody","--","/usr/bin/python3","-m","venv",str(dest/".venv"))
            ops.run(ops.runuser_path(),"-u","nobody","--",str(dest/".venv/bin/python"),"-m","pip","install","--disable-pip-version-check","-r",str(dest/"requirements.txt"))
            values={"MASI_SECRET_KEY":"fixture-only-"+"x"*60,"MASI_DATA_DIR":str(data),"MASI_PUBLIC_HOST":"site.example.test","MASI_PANEL_HOST":"panel.example.test","MASI_SMTP_ENABLED":"0","MASI_NOTIFICATIONS_ENABLED":"0"}
            ops.app_run(dest,"manage.py","check","--deploy",values=values)
            ops.app_run(dest,"manage.py","migrate","--noinput",values=values)
            ops.app_run(dest,"manage.py","migrate","--noinput",values=values)
        db=data/"auth.sqlite3"
        assert db.stat().st_uid==account.pw_uid
        with sqlite3.connect(db) as con:
            assert con.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
            assert con.execute("SELECT COUNT(*) FROM django_migrations").fetchone()[0]>0
        print("PASS: actual runuser with sanitized PATH, native venv, Django deploy check, repeat migration and SQLite ownership")
if __name__=="__main__":main()
