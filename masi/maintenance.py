"""Guarded operations. Never run on an unowned host or use unverified release assets."""
import json
import os
import re
import shutil
import sqlite3
import tempfile
import getpass
import ipaddress
import hashlib
from contextlib import closing
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.parse import urlsplit
from datetime import datetime,timezone
from . import ops as o, deployment as d

def require_active():
    state=o.load_state()
    if (d.CONF/"recovery.json").exists():
        raise RuntimeError("interrupted maintenance: inspect protected recovery.json before continuing")
    if state.get("phase")!="active":
        raise RuntimeError("active installation required")
    o.assert_managed(o.proxy_path(state))
    if state.get("proxy","nginx")=="caddy":
        from . import caddy_proxy
        caddy_proxy.service_check(o)
        caddy_proxy.verify_synced(o)
    for n in o.NAMES:
        o.assert_managed(d.UNIT/n)
    o.check_cli()
    if not o.CURRENT.is_symlink() or o.CURRENT.resolve().parent!=d.ROOT/"releases":
        raise RuntimeError("invalid active release")
    return state

def size(path):
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())

def safe_tree(path):
    if path.is_symlink() or any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in path.rglob("*")):
        raise RuntimeError("unsafe data tree")
    for p in [path,*path.rglob("*")]:
        if p.is_mount():
            raise RuntimeError("mount point inside project tree")

def check_space():
    if shutil.disk_usage(d.DATA.parent).free < o.MIN_FREE+2*size(d.DATA):
        raise RuntimeError("insufficient free disk for rollback")

def fetch(url,limit):
    with urlopen(Request(url,headers={"User-Agent":"Masi-English-Updater/1"}),timeout=30) as r:
        parsed=urlsplit(r.geturl())
        if parsed.scheme!="https" or parsed.hostname not in ("api.github.com","github.com","release-assets.githubusercontent.com","objects.githubusercontent.com"):
            raise ValueError("unexpected download destination")
        data=r.read(limit+1)
    if len(data)>limit:
        raise ValueError("download size exceeded")
    return data

def release_download(args,directory):
    if args.tag and not d.VERSION_RE.fullmatch(args.tag):
        raise ValueError("stable version required")
    endpoint="https://api.github.com/repos/"+d.REPO+"/releases/"+("tags/"+args.tag if args.tag else "latest")
    info=json.loads(fetch(endpoint,1024*1024))
    tag,url,digest=d.release_asset(info,args.sha256)
    if args.tag and tag!=args.tag:
        raise ValueError("release tag mismatch")
    archive=directory/"release.tar.gz"
    archive.write_bytes(fetch(url,64*1024*1024))
    d.verify_digest(archive,digest)
    return archive,digest,tag

def restart_web(state):
    o.ctl("start","masi-english.socket","masi-english.service")
    o.health(state)
    o.health(state,tls=True)

def integrity(data):
    for name in ("auth.sqlite3","schedule.sqlite3"):
        path=data/name
        if not path.is_file() or path.is_symlink():
            raise ValueError("missing backup database: "+name)
        with sqlite3.connect(path.as_uri()+"?mode=ro",uri=True) as db:
            if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
                raise ValueError("database integrity failed: "+name)

def check_bsc_restore_safety(data, label):
    """Refuse ordinary restore if the ledger exists or cannot be inspected."""
    path=data/"schedule.sqlite3"
    try:
        # Keep WAL-aware SQLite locking. immutable=1 can silently miss live payments.
        for candidate in (path,Path(str(path)+"-wal"),Path(str(path)+"-shm"),Path(str(path)+"-journal")):
            if candidate.is_symlink() or ((candidate==path or candidate.exists()) and not candidate.is_file()):
                raise ValueError("unsafe database path")
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
            if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
                raise ValueError("database corruption")
            # Related records still evidence prior allocations if the pool is
            # missing or empty. Address drafts can never allocate and aren't a ledger.
            for table,where in (
                ("bsc_pool",""),("bsc_dedicated",""),("bsc_final_events",""),
                ("bsc_pool_history",""),("bsc_pool_settings"," WHERE enabled<>0"),
            ):
                kind=db.execute("SELECT type FROM sqlite_master WHERE name=? COLLATE NOCASE",(table,)).fetchone()
                if kind is not None and kind!=("table",):
                    raise ValueError("unexpected ledger schema")
                if kind is not None and db.execute(f"SELECT 1 FROM {table}{where} LIMIT 1").fetchone():
                    raise RuntimeError("Dedicated BSC address ledger present ("+label+"); offline reconciliation required before restore")
    except (ValueError,sqlite3.Error,OSError):
        raise ValueError("Cannot verify dedicated BSC address ledger ("+label+"); restore refused") from None

def copy_data(source,dest):
    safe_tree(source)
    shutil.copytree(source,dest)
    # Preserve the source tree's modes; restored app data belongs to its
    # dedicated account. The rollback directory is root-private.
    import pwd
    user=pwd.getpwnam(o.USER)
    for p in [dest,*dest.rglob("*")]:
        if p==dest or p.relative_to(dest).parts[0]!="acme":
            os.chown(p,user.pw_uid,user.pw_gid)
            p.chmod(0o700 if p.is_dir() else 0o600)
    dest.chmod(0o711)

def replace_data(source,quarantine):
    # Both renames are on the same filesystem. Never delete the old tree first.
    fresh=d.DATA.parent/(".masi-data-"+os.urandom(8).hex())
    try:
        copy_data(source,fresh)
        os.rename(d.DATA,quarantine)
        try:
            os.rename(fresh,d.DATA)
        except BaseException:
            os.rename(quarantine,d.DATA)
            raise
    finally:
        if fresh.exists():
            shutil.rmtree(fresh)

def transaction(old,new,release,values,restore_source=None,*,before_restore=None):
    """Quiesce writes before copying. Keep rollback data on any rollback failure."""
    check_space()
    safe_tree(d.DATA)
    previous=o.CURRENT.resolve()
    old_env=o.ENV.read_bytes()
    old_conf=o.proxy_path(old).read_bytes()
    # Root-owned directory on the same filesystem as live data.
    work=Path(tempfile.mkdtemp(prefix=".masi-rollback-",dir=d.DATA.parent))
    rollback=work/"data"
    displaced=work/"displaced"
    timer= o.active("masi-english-notify.timer")
    crypto_timer=o.active(o.CRYPTO_UNITS[0])
    mutated=False
    d.atomic_write(work/"previous.env",old_env)
    d.atomic_write(work/"previous-proxy.conf",old_conf)
    journal=d.CONF/"recovery.json"
    d.atomic_write(journal,json.dumps({"rollback":str(work),"previous":str(previous),"state":old}))
    try:
        o.configure_proxy(old,o.config(old,maintenance=True))
        o.stop()
        copy_data(d.DATA,rollback)
        integrity(rollback)
        if restore_source is not None:
            # Close the race between the active preflight and stopping live writers.
            check_bsc_restore_safety(rollback,"quiesced live snapshot")
            check_bsc_restore_safety(restore_source,"backup snapshot")
            # Only now pause sending off-site backups; a failed ledger guard must
            # never change the backup journal or disable its timer.
            if before_restore is not None:
                before_restore()
            mutated=True
            replace_data(restore_source,displaced)
        else:
            mutated=True
        o.write_env(values)
        o.app_run(release,"manage.py","check","--deploy",values=values)
        o.app_run(release,"manage.py","migrate","--noinput",values=values)
        o.switch(release)
        retired=[(x[0],x[2]) for x in new.get("redirects",[]) if x[0] in (old["public"],old["panel"])] if new["public"]!=old["public"] else []
        if new.get("proxy","nginx")=="caddy":
            o.configure_proxy(new,o.config(new,maintenance=True,retired=[x[0] for x in retired]))
        else:
            o.configure_proxy(new,d.nginx_config(new["public"],new["panel"],new["port"],new["cert"],ipv6=new["ipv6"],maintenance=True,redirects=[x for x in new.get("redirects",[]) if x[0] not in {r[0] for r in retired}],maintenance_hosts=retired))
        restart_web(new)
        o.write_state(new)
        o.configure_proxy(new,o.config(new))
    except BaseException:
        try:
            o.stop()
            if mutated:
                replace_data(rollback,work/"failed")
                o.switch(previous)
                d.atomic_write(o.ENV,old_env)
            o.write_state(old)
            o.configure_proxy(old,old_conf)
            restart_web(old)
            if timer:
                o.ctl("start","masi-english-notify.timer")
            if crypto_timer:
                o.ctl("start",o.CRYPTO_UNITS[0])
        except BaseException:
            print("Rollback requires operator recovery; protected data retained at "+str(work))
            raise
        journal.unlink(missing_ok=True)
        shutil.rmtree(work)
        raise
    # Commit point: public traffic is now accepted. Do not rewind data after it.
    journal.unlink(missing_ok=True)
    shutil.rmtree(work)
    if timer:
        o.ctl("start","masi-english-notify.timer")
    if crypto_timer:
        o.ctl("start",o.CRYPTO_UNITS[0])
    o.status()

def update(args):
    with o.lock():
        old=require_active()
        check_space()
        with tempfile.TemporaryDirectory(prefix="masi-update-") as tmp:
            archive,digest,tag=release_download(args,Path(tmp))
            if digest==old["sha256"]:
                print("Already installed: "+old["version"])
                return
            if tuple(map(int,tag[1:].split(".")))<tuple(map(int,old["version"].split("."))):
                raise ValueError("downgrade is not an update; use a compatible backup")
            release,version=o.stage(archive,digest)
            if "v"+version!=tag:
                raise ValueError("bundle version mismatch")
            if old.get("proxy","nginx")=="caddy" and not (release/"masi/caddy_proxy.py").is_file():
                raise RuntimeError("new release lacks Caddy support")
            new=dict(old,version=version,release=release.name,sha256=digest)
            transaction(old,new,release,o.read_env())

def domain(args):
    with o.lock():
        old=require_active()
        public,panel=d.domains(args.public,args.panel)
        if (public,panel)==(old["public"],old["panel"]):
            o.status()
            return
        if {public,panel}&{old["public"],old["panel"]}:
            raise ValueError("both replacement hosts must be distinct from previous hosts")
        if {public,panel}&{x[0] for x in old.get("redirects",[])}:
            raise ValueError("new hosts cannot reuse existing redirect names")
        o.preflight(public,panel,args.ip,backend=old.get("proxy","nginx"))
        old_conf=d.NGINX.read_bytes()
        new=dict(old,public=public,panel=panel,ips=args.ip,
                 ipv6=old["ipv6"] or any(ipaddress.ip_address(x).version==6 for x in args.ip),
                 cert=d.cert_name(public,panel),redirects=[(x[0],public if x[1]==old["public"] else panel,x[2]) for x in old.get("redirects",[])]+[(old["public"],public,old["cert"]),(old["panel"],panel,old["cert"])])
        values=o.read_env()
        values.update(MASI_PUBLIC_HOST=public,MASI_PANEL_HOST=panel)
        if values.get("MASI_FROM_EMAIL")=="support@"+old["public"]:
            values["MASI_FROM_EMAIL"]="support@"+public
        values["MASI_GOOGLE_VERIFICATION_FILE"]=""
        # Keep old hosts serving while acquiring the new cert. Never edit DNS.
        try:
            if old.get("proxy","nginx")=="caddy":
                from . import caddy_proxy
                o.configure_proxy(old,caddy_proxy.render(old,challenge=[public,panel]))
                for host in (public,panel):
                    for _ in range(60):
                        result=o.run("curl","--noproxy","*","-sS","--max-time","5","--resolve",host+":443:127.0.0.1","-o","/dev/null","-w","%{http_code}","https://"+host+"/healthz",capture=True,check=False)
                        if result.returncode==0 and result.stdout=="503":
                            break
                        __import__("time").sleep(1)
                    else:
                        raise RuntimeError("Caddy TLS validation failed for "+host)
            else:
                o.configure_proxy(old,d.nginx_config(old["public"],old["panel"],old["port"],old["cert"],ipv6=new["ipv6"],redirects=old.get("redirects",[]),challenge_only=[public,panel]))
                o.issue_cert(new)
        finally:
            o.configure_proxy(old,old_conf)
        transaction(old,new,o.CURRENT.resolve(),values)

def read_backup_env(path):
    import shlex
    values={}
    for line in path.read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        key,value=line.split("=",1)
        if not re.fullmatch(r"MASI_[A-Z0-9_]+",key):
            raise ValueError("invalid backup environment")
        pieces=shlex.split(value)
        if len(pieces)!=1:
            raise ValueError("invalid backup environment")
        values[key]=pieces[0]
    return values

def restore(args):
    import time
    with o.lock():
        started=time.monotonic()
        old=require_active()
        check_space()
        archive=Path(args.archive).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="masi-restore-",dir=d.BACKUPS) as tmp:
            temp=Path(tmp)
            if archive.is_dir():
                from . import backup as b
                assembled=temp/"assembled.tar.gz.gpg"
                b.join_archive(archive,assembled)
                archive=assembled
            d.verify_digest(archive,args.sha256)
            plain=temp/"backup.tar.gz"
            password=getpass.getpass("Backup passphrase: ")
            encryption=o.decrypt_backup(archive,plain,password,getattr(args,"private_key",None))
            out=temp/"contents";out.mkdir()
            d.extract_checked(plain,out,strip_root=True,limit=10*1024**3)
            saved=json.loads((out/"state.json").read_text())
            try:
                integrity(out/"data")
            except sqlite3.Error:
                raise ValueError("Cannot verify backup database integrity; restore refused") from None
            d.verify_digest(out/"bundle.tar.gz",saved["sha256"])

            # Restore on an independently installed host: keep its TLS and domains.
            from . import backup as b
            captured_at=None
            if (out/"manifest.json").is_file():
                if encryption!="aead":
                    raise ValueError("format 2 requires authenticated AES256-OCB encryption")
                captured_at=b.verify_manifest(out)["captured_at"]
                if not getattr(args,"secrets_file",None):
                    raise ValueError("format 2 requires --secrets-file from your offline secret store")
                external=Path(args.secrets_file)
                if external.is_symlink() or not external.is_file() or external.stat().st_uid!=0 or external.stat().st_mode&0o077:
                    raise ValueError("external environment must be a root-private regular file (0600)")
                values=b.restored_values(out,read_backup_env(external))
            else:
                # Legacy v1 encrypted archives remain readable; never emit them again.
                values=read_backup_env(out/"env")
                if len(values.get("MASI_SECRET_KEY",""))<50:
                    raise ValueError("invalid legacy backup environment")
            check_bsc_restore_safety(d.DATA,"live database")
            check_bsc_restore_safety(out/"data","backup database")
            values.update(b.DISABLED)
            values.update(MASI_PUBLIC_HOST=old["public"],MASI_PANEL_HOST=old["panel"],MASI_DATA_DIR=str(d.DATA),
                          MASI_SMTP_ENABLED="0",MASI_NOTIFICATIONS_ENABLED="0",MASI_PAYPAL_SANDBOX_ENABLED="0",
                          MASI_ORDER_HOLDS_ENABLED="0",MASI_LEGACY_DIRECT_BOOKINGS_ENABLED="0",MASI_GOOGLE_VERIFICATION_FILE="")
            release,version=o.stage(out/"bundle.tar.gz",saved["sha256"])
            if saved["version"]!=version:
                raise ValueError("backup bundle version mismatch")
            shutil.copytree(d.DATA/"acme",out/"data"/"acme")
            if old.get("proxy","nginx")=="caddy" and not (release/"masi/caddy_proxy.py").is_file():
                raise RuntimeError("backup version lacks Caddy support; refusing incompatible restore")
            new=dict(old,release=release.name,version=version,sha256=saved["sha256"])
            print("Restore replaces live data with backup version "+version+"; outgoing transports disabled.")
            if input("Type RESTORE MASI ENGLISH: ")!="RESTORE MASI ENGLISH":
                raise RuntimeError("restore cancelled")
            print("Creating a fresh authenticated local rollback backup before restore.")
            o.backup_locked(old,o.backup_password())
            from . import backup_worker
            transaction(old,new,release,values,out/"data",before_restore=backup_worker.pause_for_restore)
            try:
                backup_worker.record_restore(args.sha256.lower(),captured_at,time.monotonic()-started)
            except (OSError,ValueError,RuntimeError):
                # Data commit already succeeded; never misreport a receipt failure as rollback.
                print("Restore applied, but receipt could not be written; recovery test is not recorded.")

def uninstall(args):
    with o.lock():
        state=require_active()
        for path in (d.ROOT,d.CONF,d.DATA,d.BACKUPS):
            # Releases contain virtualenv symlinks; never follow them on removal.
            if path.is_symlink() or path.is_mount() or any(p.is_mount() for p in path.rglob("*") if not p.is_symlink()):
                raise RuntimeError("unsafe project removal path")
        paths=[d.ROOT,d.CONF,d.DATA,o.proxy_path(state),d.CLI]+[d.UNIT/n for n in (*o.NAMES,*o.CRYPTO_UNITS)]
        for p in paths:
            print(str(p),size(p) if p.is_dir() else "")
        print(str(d.BACKUPS),size(d.BACKUPS),"optional")
        print("Certificates retained for manual shared-use verification; shared proxy, DNS and other services untouched.")
        if input("Type MASI ENGLISH: ")!="MASI ENGLISH":
            raise RuntimeError("uninstall cancelled")
        delete_backups=input("Type DELETE BACKUPS to remove local backups; otherwise retain: ")=="DELETE BACKUPS"
        o.stop()
        try:
            o.configure_proxy(state,None)
        except BaseException:
            restart_web(state)
            o.ctl("start","masi-english-notify.timer")
            if (d.UNIT/o.CRYPTO_UNITS[0]).exists(): o.ctl("start",o.CRYPTO_UNITS[0])
            raise
        from . import backup_worker
        backup_worker.remove_worker(delete_backups)
        o.ctl("disable","masi-english.socket","masi-english-notify.timer",o.CRYPTO_UNITS[0],check=False)
        for n in (*o.NAMES,*o.CRYPTO_UNITS):
            p=d.UNIT/n
            o.assert_managed(p)
            p.unlink(missing_ok=True)
        o.ctl("daemon-reload")
        o.check_cli()
        if d.CLI.is_symlink():
            d.CLI.unlink()
        for p in (d.ROOT,d.DATA,d.CONF):
            shutil.rmtree(p)
        if delete_backups:
            shutil.rmtree(d.BACKUPS)
        else:
            d.atomic_write(d.BACKUPS/".masi-retained",d.MARKER+"\n")
        o.run("userdel",o.USER,check=False)
        print("Masi English removed. Local backups "+("removed" if delete_backups else "retained"))
