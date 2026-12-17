"""Root-controlled timer using the same backup_locked operation as ms backup.
Public-key encryption on source, private key held offline. No external send
without a root-verified private chat and explicit configuration.
"""
import json,os,pwd,re,secrets,shutil,subprocess,time
from pathlib import Path
from datetime import datetime,timezone
from . import ops as o,deployment as d,backup as b,backup_control as c
from .backup_telegram import Telegram,TransportError
from . import backup_credentials as credentials

TIMER="masi-english-backup.timer"
SERVICE="masi-english-backup.service"
ACTIVE={"preparing","queued","sending","verifying"}
MAX_ATTEMPTS=3

def settings_path():return d.CONF/"backup-transport.json"
def enrollment_path():return d.CONF/"backup-enrollment.json"
def journal_path():return d.CONF/"backup-jobs.json"
def key_path():return d.CONF/"backup-public.asc"
def credential_key():return d.CONF/credentials.PRIVATE_NAME
def now():return datetime.now(timezone.utc).isoformat()
def read_json(path,default=None):
    if not path.exists():
        return default
    return json.loads(o.private_file(path).read_text())
def save(path,data):
    d.atomic_write(path,json.dumps(data,ensure_ascii=False,sort_keys=True)+"\n",0o600)
def journal():
    return read_json(journal_path(),{"daily":False,"daily_date":"","jobs":[],"seen":[],"last_test":None,"paused":False})
def safe_report_root():
    gid=pwd.getpwnam(o.USER).pw_gid
    root=c.REPORT_ROOT
    if root.is_symlink() or (root.exists() and (not root.is_dir() or root.stat().st_uid!=0 or root.stat().st_mode&0o022)):
        raise RuntimeError("unsafe backup report directory")
    marker=root/".owned"
    if not root.exists():
        root.mkdir(mode=0o750)
        d.atomic_write(marker,d.MARKER+"\n",0o600)
    elif not marker.is_file() or marker.is_symlink() or marker.stat().st_uid!=0 or marker.read_text().strip()!=d.MARKER:
        raise RuntimeError("backup report directory lacks ownership marker")
    for p in (root,root/"exports"):
        if p.is_symlink() or (p.exists() and (not p.is_dir() or p.stat().st_uid!=0 or p.stat().st_mode&0o022)):
            raise RuntimeError("unsafe backup report directory")
        p.mkdir(mode=0o750,exist_ok=True)
        os.chown(p,0,gid);p.chmod(0o750)
    return gid
def report(j,configured=True):
    gid=safe_report_root()
    result={"configured":configured,"daily":j["daily"],"daily_utc":"02:00","paused":j.get("paused",False),
            "last_test":j["last_test"],"last_restore":read_json(d.CONF/"backup-restore.json"),
            "credential_ready": (configured or enrollment_path().is_file()) and (c.REPORT_ROOT/credentials.PUBLIC_NAME).is_file(),
            "credential_result":j.get("credential_result",""),
            "jobs":[{k:row.get(k) for k in ("id","state","created_at","captured_at","bytes","sha256","archive","export_ready","archive_structure_verified","archive_decryption_verified","error","remote_verified_at")} for row in reversed(j["jobs"][-30:])]}
    result["last_verified"]=next((r for r in result["jobs"] if r["state"]=="remote_verified" and r["archive_structure_verified"]),None)
    path=c.REPORT_ROOT/"status.json"
    d.atomic_write(path,json.dumps(result,ensure_ascii=False,sort_keys=True)+"\n",0o640)
    os.chown(path,0,gid)
def persist(j,*,configured=True):
    save(journal_path(),j)
    report(j,configured=configured)
def install_timer():
    units={SERVICE:d.MARKER+"""
[Unit]
Description=Masi English encrypted backup delivery
After=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/local/bin/ms backup-tick
Environment=PATH=/usr/sbin:/usr/bin:/sbin:/bin
TimeoutStartSec=30min
UMask=0077
""",TIMER:d.MARKER+"""
[Unit]
Description=Masi English backup scheduler
[Timer]
OnCalendar=*-*-* *:*:00
Persistent=true
Unit=masi-english-backup.service
[Install]
WantedBy=timers.target
"""}
    for name,value in units.items():
        o.assert_managed(d.UNIT/name);d.atomic_write(d.UNIT/name,value,0o644)
    o.ctl("daemon-reload")
    o.ctl("enable","--now",TIMER)

def verified_recovery_key(args):
    import tempfile
    key=o.private_file(args.recipient_key)
    with tempfile.TemporaryDirectory() as tmp:
        plain=Path(tmp)/"test";plain.write_bytes(b"Masi recovery public key test")
        o.encrypt_public(plain,Path(tmp)/"test.gpg",key,args.fingerprint)
    return key

def prepare_browser_enrollment(args,j):
    if settings_path().exists():
        raise ValueError("backup destination already connected; use panel to rotate its token or CLI for a new chat")
    if type(args.chat_id) is not int or not 0<args.chat_id<2**52:
        raise ValueError("positive owner-controlled private chat ID required")
    key=verified_recovery_key(args)
    safe_report_root()
    if credential_key().exists():
        o.private_file(credential_key())
    credentials.publish_key(credential_key(),c.REPORT_ROOT,rotate=True)
    d.atomic_write(key_path(),key.read_bytes(),0o600)
    save(enrollment_path(),{"chat":args.chat_id,"fingerprint":args.fingerprint.upper()})
    j.update(daily=False,paused=False,last_test=None,credential_result="")
    persist(j,configured=False)
    install_timer()
    print("Private chat authorization recorded. Enter the dedicated bot token and approved private chat ID in the owner backup panel. No message was sent; daily backups remain disabled.")

def setup(args):
    with o.lock():
        state=o.load_state()
        if state.get("phase")!="active":
            raise RuntimeError("active Masi installation required")
        j=journal()
        if any(row["state"] in ACTIVE for row in j["jobs"]):
            raise RuntimeError("finish or review pending delivery before reconfiguration")
        if getattr(args,"browser",False):
            prepare_browser_enrollment(args,j)
            return
        import getpass
        token=getpass.getpass("Dedicated Telegram bot token: ")
        chat=int(input("Private owner Telegram chat id: ").strip())
        api=Telegram(token,chat)
        api.check_private()
        challenge=secrets.token_hex(4)
        api.message("Masi English backup destination confirmation: "+challenge)
        if input("Enter the confirmation code received in the private chat: ").strip()!=challenge:
            raise RuntimeError("destination confirmation failed")
        key=verified_recovery_key(args)
        safe_report_root()
        d.atomic_write(key_path(),key.read_bytes(),0o600)
        save(settings_path(),{"token":token,"chat":chat,"fingerprint":args.fingerprint.upper(),"confirmed_at":now()})
        enrollment_path().unlink(missing_ok=True)
        j.update(daily=False,paused=False,last_test={"state":"destination_confirmed","time":now()},credential_result="")
        persist(j)
        install_timer()
        print("Private destination confirmed. Configure daily backups in the owner panel; keep the recovery key and original environment offline.")

def export_ciphertext(job):
    gid=safe_report_root()
    src=d.BACKUPS/job["archive"]
    out=c.REPORT_ROOT/"exports"/src.name
    if out.exists() or out.is_symlink():
        raise RuntimeError("backup export collision")
    if shutil.disk_usage(out.parent).free<o.MIN_FREE+src.stat().st_size:
        return False
    import tempfile
    fd,temp=tempfile.mkstemp(prefix=".export-",dir=out.parent)
    os.close(fd);temp=Path(temp)
    try:
        shutil.copyfile(src,temp)
        if b.digest(temp)!=job["sha256"]:
            raise RuntimeError("encrypted export checksum mismatch")
        os.chown(temp,0,gid);temp.chmod(0o640)
        os.replace(temp,out)
        return True
    finally:
        temp.unlink(missing_ok=True)

def active_job(j):
    return next((row for row in j["jobs"] if row["state"] in ACTIVE),None)

def create_job(j,config,request):
    job={"id":secrets.token_hex(12),"request":request,"state":"preparing","created_at":now(),"error":None,"export_ready":False}
    j["jobs"].append(job);persist(j)
    try:
        info=o.backup_locked(o.load_state(),recipient_key=key_path(),fingerprint=config["fingerprint"])
        archive=Path(info["path"])
        job.update({k:v for k,v in info.items() if k!="path"})
        job["archive"]=archive.name
        directory=d.BACKUPS/(job["id"]+".parts")
        directory.mkdir(mode=0o700)
        manifest=b.split_archive(archive,directory)
        parts=manifest["parts"]+[{"name":"parts.json","bytes":(directory/"parts.json").stat().st_size,"sha256":b.digest(directory/"parts.json")}]
        job["parts"]=[dict(part,state="pending",attempts=0,verify_attempts=0,retry_at=0) for part in parts]
        job["export_ready"]=export_ciphertext(job)
        job["state"]="queued"
    except Exception:
        # Keep any encrypted archive already produced; do not print transport or key errors.
        job["state"]="failed";job["error"]="backup_or_export_failed"
    persist(j)
    return job

def fail_part(j,job,part,exc,verify=False):
    key="verify_attempts" if verify else "attempts"
    if exc.uncertain and not verify:
        part["state"]="uncertain";job["state"]="needs_review"
    elif exc.retryable and part[key]<MAX_ATTEMPTS:
        part["state"]="sent" if verify else "pending"
        part["retry_at"]=time.time()+exc.delay
        job["state"]="queued"
    else:
        part["state"]="failed";job["state"]="remote_failed"
    job["error"]=exc.code;persist(j)

def deliver(j,job,api):
    if job["state"]=="preparing":
        job.update(state="failed",error="backup_interrupted");persist(j);return
    if any(p["state"]=="inflight" for p in job["parts"]):
        job.update(state="needs_review",error="delivery_interrupted_uncertain");persist(j);return
    part=next((p for p in job["parts"] if p["state"]!="verified"),None)
    if part is None:
        job.update(state="remote_verified",error=None,remote_verified_at=now());persist(j);return
    if time.time()<part["retry_at"]:
        return
    directory=d.BACKUPS/(job["id"]+".parts")
    path=directory/part["name"]
    if path.is_symlink() or not path.is_file() or path.stat().st_size!=part["bytes"] or b.digest(path)!=part["sha256"]:
        job.update(state="remote_failed",error="local_chunk_integrity_failed");persist(j);return
    if part["state"]=="sent":
        if part["verify_attempts"]>=MAX_ATTEMPTS:
            job.update(state="remote_failed",error="telegram_verify_attempts_exhausted");persist(j);return
        part["verify_attempts"]+=1;job["state"]="verifying";persist(j)
        try:
            api.verify(part["file_id"],part["bytes"],part["sha256"])
        except TransportError as exc:
            fail_part(j,job,part,exc,True);return
        part["state"]="verified";job["state"]="queued";job["error"]=None;persist(j)
        if all(p["state"]=="verified" for p in job["parts"]):
            job.update(state="remote_verified",remote_verified_at=now());persist(j)
        return
    if part["state"]!="pending":
        job.update(state="needs_review",error="unexpected_delivery_state");persist(j);return
    if part["attempts"]>=MAX_ATTEMPTS:
        job.update(state="remote_failed",error="telegram_send_attempts_exhausted");persist(j);return
    part["attempts"]+=1
    try:
        api.check_private()
    except TransportError as exc:
        fail_part(j,job,part,exc);return
    # Persist before mutation: an ambiguous response is never automatically resent.
    part["state"]="inflight";job["state"]="sending";persist(j)
    try:
        part["file_id"]=api.send(path,"Masi encrypted backup "+job["archive"]+" · "+part["name"])
    except TransportError as exc:
        fail_part(j,job,part,exc);return
    part["state"]="sent";part["retry_at"]=0;job["state"]="queued";job["error"]=None;persist(j)

def requests():
    result=o.app_run(o.CURRENT.resolve(),"-m","masi.backup_control","pending",capture=True)
    return json.loads(result.stdout)
def acknowledge(identifier):
    o.app_run(o.CURRENT.resolve(),"-m","masi.backup_control","ack",identifier,capture=True)
def apply_panel_credentials(j,config,*,initial=False):
    root=c.REPORT_ROOT
    if not credential_key().is_file() or not (root/credentials.PUBLIC_NAME).is_file():
        safe_report_root()
        if credential_key().exists():
            o.private_file(credential_key())
        credentials.publish_key(credential_key(),root)
    if any(row["state"] in ACTIVE for row in j["jobs"]):
        return None if initial else config
    result=o.app_run(o.CURRENT.resolve(),"-m","masi.backup_control","credential-pending",capture=True)
    sealed=json.loads(result.stdout)
    if not isinstance(sealed,str) or not re.fullmatch(r"[A-Za-z0-9+/]{512}",sealed):
        return None if initial else config
    try:
        token,chat=credentials.open_candidate(o.private_file(credential_key()),sealed)
        # Web credentials can rotate the dedicated bot, never reroute backups.
        if chat!=config["chat"]:
            raise ValueError("destination differs from root authorization")
        Telegram(token,chat).check_private()
    except (TransportError,ValueError,TypeError):
        j["credential_result"]="failed"
        if initial:
            config=None
    else:
        config={**config,"token":token}
        if initial:
            config["confirmed_at"]=now()
            j.update(daily=False,last_test={"state":"destination_confirmed","time":now()})
        save(settings_path(),config)
        if initial:
            enrollment_path().unlink(missing_ok=True)
        j["credential_result"]="saved"
    persist(j,configured=(config is not None))
    o.app_run(o.CURRENT.resolve(),"-m","masi.backup_control","credential-clear",sealed,capture=True)
    return config

def tick():
    with o.lock():
        config=read_json(settings_path())
        enrollment=read_json(enrollment_path()) if not config else None
        if not config and not enrollment:
            return
        j=journal()
        if j.get("paused"):
            return
        if enrollment:
            # First activation never executes existing requests or sends anything.
            apply_panel_credentials(j,enrollment,initial=True)
            return
        try:
            config=apply_panel_credentials(j,config)
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
            # Credential maintenance must not interrupt existing backups.
            # Nothing from unprivileged input is logged.
            pass
        api=Telegram(config["token"],config["chat"])
        if j.get("last_test") and j["last_test"]["state"]=="sending":
            j["last_test"]={"state":"uncertain","time":now()};persist(j)
        for req in requests():
            identifier=req.get("id","");action=req.get("action")
            if not re.fullmatch(r"[a-f0-9]{32}",identifier) or action not in c.ACTIONS:
                raise RuntimeError("invalid backup control request")
            if identifier in j["seen"]:
                acknowledge(identifier);continue
            j["seen"]=(j["seen"]+[identifier])[-1000:]
            if action.startswith("daily-"):
                j["daily"]=action=="daily-on";persist(j)
            elif action=="manual":
                persist(j)
                if not active_job(j):
                    create_job(j,config,identifier)
            elif action=="test":
                j["last_test"]={"state":"sending","time":now()};persist(j)
                try:
                    api.check_private();api.message("Masi English private backup connection test; no user data.")
                    j["last_test"]={"state":"ok","time":now()}
                except TransportError as exc:
                    j["last_test"]={"state":"uncertain" if exc.uncertain else "failed","time":now(),"error":exc.code}
                persist(j)
            acknowledge(identifier)
        clock=datetime.now(timezone.utc);day=clock.date().isoformat()
        if j["daily"] and clock.hour>=2 and j["daily_date"]!=day and not active_job(j):
            j["daily_date"]=day;persist(j);create_job(j,config,"daily:"+day)
        job=active_job(j)
        if job:
            deliver(j,job,api)
        else:
            report(j)

def pause_for_restore():
    if settings_path().exists() or enrollment_path().exists():
        j=journal();j["paused"]=True;j["daily"]=False
        for row in j["jobs"]:
            if row["state"] in ACTIVE:
                row.update(state="needs_review",error="delivery_paused_for_restore")
        persist(j,configured=settings_path().exists())
        o.ctl("disable","--now",TIMER,check=False)

def record_restore(checksum,captured,elapsed):
    save(d.CONF/"backup-restore.json",{"sha256":checksum,"captured_at":captured,"restored_at":now(),"elapsed_seconds":round(elapsed,2)})
    report(journal(),configured=settings_path().exists())

def remove_worker(delete_backups):
    for name in (TIMER,SERVICE):
        o.assert_managed(d.UNIT/name)
    if (d.UNIT/TIMER).exists():
        o.ctl("disable","--now",TIMER,check=False)
    if (d.UNIT/SERVICE).exists():
        o.ctl("stop",SERVICE,check=False)
    for name in (TIMER,SERVICE):
        (d.UNIT/name).unlink(missing_ok=True)
    if c.REPORT_ROOT.exists():
        marker=c.REPORT_ROOT/".owned"
        if c.REPORT_ROOT.is_symlink() or c.REPORT_ROOT.stat().st_uid!=0 or c.REPORT_ROOT.stat().st_mode&0o022 or marker.is_symlink() or not marker.is_file() or marker.stat().st_uid!=0 or marker.read_text().strip()!=d.MARKER:
            raise RuntimeError("unsafe backup report directory")
        if delete_backups:
            shutil.rmtree(c.REPORT_ROOT)
        else:
            (c.REPORT_ROOT/"status.json").unlink(missing_ok=True)
    o.ctl("daemon-reload")
