"""Unprivileged requests and read-only reports for the existing root backup CLI."""
import json,os,re,secrets,sqlite3,stat,sys
from pathlib import Path
from datetime import datetime,timezone

REPORT_ROOT=Path("/var/lib/masi-english-backup")
QUEUE_NAME="backup-control.sqlite3"
ACTIONS=("manual","test","daily-on","daily-off")
ARCHIVE=re.compile(r"masi-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{6}\.tar\.gz\.gpg\Z")

def queue(data_dir):
    db=sqlite3.connect(Path(data_dir)/QUEUE_NAME,timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY,action TEXT UNIQUE,created TEXT)")
    return db

def submit(data_dir,action):
    if action not in ACTIONS:
        raise ValueError("invalid backup action")
    with queue(data_dir) as db:
        if action.startswith("daily-"):
            db.execute("DELETE FROM pending WHERE action IN ('daily-on','daily-off')")
        result=db.execute("INSERT OR IGNORE INTO pending VALUES(?,?,?)",
            (secrets.token_hex(16),action,datetime.now(timezone.utc).isoformat()))
        return bool(result.rowcount)

def pending(data_dir):
    with queue(data_dir) as db:
        return [{"id":r[0],"action":r[1]} for r in db.execute("SELECT id,action FROM pending ORDER BY created LIMIT 8")]

def ack(data_dir,identifier):
    if not re.fullmatch(r"[a-f0-9]{32}",identifier):
        raise ValueError("invalid request id")
    with queue(data_dir) as db:
        db.execute("DELETE FROM pending WHERE id=?",(identifier,))

def report():
    path=REPORT_ROOT/"status.json"
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        return {"configured":False,"daily":False,"jobs":[],"last_restore":None}
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022 or info.st_size>1024*1024:
            raise ValueError("unsafe backup status")
        return json.load(f)

def export_file(name):
    if not ARCHIVE.fullmatch(name):
        raise ValueError("invalid backup file")
    status=report()
    if not any(j.get("archive")==name and j.get("export_ready") for j in status["jobs"]):
        raise FileNotFoundError("backup export unavailable")
    fd=os.open(REPORT_ROOT/"exports"/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    f=os.fdopen(fd,"rb")
    st=os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o027:
        f.close()
        raise ValueError("unsafe backup export")
    return f

def main():
    data=os.environ["MASI_DATA_DIR"]
    if sys.argv[1:]==["pending"]:
        print(json.dumps(pending(data)))
    elif len(sys.argv)==3 and sys.argv[1]=="ack":
        ack(data,sys.argv[2])
    elif sys.argv[1:]==["credential-pending"]:
        from . import backup_credentials
        print(json.dumps(backup_credentials.pending(data)))
    elif len(sys.argv)==3 and sys.argv[1]=="credential-clear":
        from . import backup_credentials
        backup_credentials.clear(data,sys.argv[2])
    else:
        raise ValueError("unknown control operation")
if __name__=="__main__":main()
