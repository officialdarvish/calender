"""Disposable VM acceptance test: real maintenance transaction and deliberate
migration failure, with only fixture data. Not a published-release update test.
Run ONLY from an already installed, independently verified stable bundle.
"""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from masi import ops as o,maintenance as m,deployment as d

MARKER=Path("/root/masi-disposable-lab")
def verify_fixture_only(state,args):
    if not MARKER.is_file() or MARKER.is_symlink() or MARKER.read_text().strip()!="MASI DISPOSABLE TEST ONLY":
        raise RuntimeError("disposable VM marker required")
    if (state["public"],state["panel"])!=(args.public,args.panel):
        raise RuntimeError("test host names must match installed state")
    if any(n=="masienglish.ir" or n.endswith(".masienglish.ir") for n in (args.public,args.panel)):
        raise RuntimeError("production host names forbidden")
    env=o.read_env()
    for k in ("MASI_NOTIFICATIONS_ENABLED","MASI_SMTP_ENABLED","MASI_PAYPAL_SANDBOX_ENABLED","MASI_TON_TESTNET_ENABLED"):
        if env.get(k)=="1":
            raise RuntimeError("outbound transports must be disabled")
    with sqlite3.connect((d.DATA/"auth.sqlite3").as_uri()+"?mode=ro",uri=True) as db:
        accounts=db.execute("SELECT username,email FROM auth_user").fetchall()
    if not accounts or any(not name.endswith("@example.test") or (email and not email.endswith("@example.test")) for name,email in accounts):
        raise RuntimeError("only explicitly created @example.test fixture accounts allowed")
    if args.confirm!="MASI DISPOSABLE TEST ONLY":
        raise RuntimeError("explicit disposable confirmation required")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public",required=True)
    parser.add_argument("--panel",required=True)
    parser.add_argument("--confirm",required=True)
    args=parser.parse_args()
    o.root()
    with o.lock():
        state=m.require_active()
        verify_fixture_only(state,args)
        previous=o.CURRENT.resolve()
        marker_code="import os,sqlite3; p=os.path.join(os.environ['MASI_DATA_DIR'],'schedule.sqlite3'); db=sqlite3.connect(p); db.execute('CREATE TABLE IF NOT EXISTS masi_lab_probe(value TEXT NOT NULL)'); db.execute('DELETE FROM masi_lab_probe'); db.execute('INSERT INTO masi_lab_probe VALUES (?)',('fixture-before',)); db.commit(); db.close()"
        change_code="import os,sqlite3; p=os.path.join(os.environ['MASI_DATA_DIR'],'schedule.sqlite3'); db=sqlite3.connect(p); db.execute('UPDATE masi_lab_probe SET value=?',('fixture-migration-failure',)); db.commit(); db.close()"
        original=o.app_run
        original(previous,"-c",marker_code)
        def fail_migration(dest,*cmd,**kwargs):
            if "migrate" in cmd:
                original(dest,"-c",change_code,**kwargs)
                raise RuntimeError("INTENTIONAL_FIXTURE_MIGRATION_FAILURE")
            return original(dest,*cmd,**kwargs)
        with patch.object(o,"app_run",side_effect=fail_migration):
            try:
                m.transaction(state,state,previous,o.read_env())
            except RuntimeError as exc:
                if str(exc)!="INTENTIONAL_FIXTURE_MIGRATION_FAILURE":
                    raise
            else:
                raise RuntimeError("expected migration failure did not occur")
        with sqlite3.connect((d.DATA/"schedule.sqlite3").as_uri()+"?mode=ro",uri=True) as db:
            if db.execute("SELECT value FROM masi_lab_probe").fetchall()!=[("fixture-before",)]:
                raise RuntimeError("rollback data mismatch")
        if o.CURRENT.resolve()!=previous or o.load_state()!=state or (d.CONF/"recovery.json").exists():
            raise RuntimeError("rollback version or state mismatch")
        o.health(state,tls=True)
        print(json.dumps({"vm_migration_rollback":"PASS","version":state["version"],"probe":"fixture-before","scope":"real installed service and maintenance transaction; injected migrate failure, not remote update download"}))
if __name__=="__main__":
    main()
