"""Development deployment candidate. Only dedicated paths and units are managed."""
import argparse
import contextlib
import fcntl
import getpass
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime,timezone
from . import deployment as d
from .backup import snapshot
from . import caddy_proxy as caddy

USER="masi-english"
STATE=d.CONF/"state.json"
ENV=d.CONF/"env"
OWNER=d.CONF/"owned"
CURRENT=d.ROOT/"current"
NAMES=("masi-english.socket","masi-english.service","masi-english-notify.timer","masi-english-notify.service")
CRYPTO_UNITS=("masi-english-crypto.timer","masi-english-crypto.service")
MIN_FREE=1024**3

def run(*args, capture=False, check=True, env=None, cwd=None, input=None):
    return subprocess.run([str(x) for x in args],check=check,
          stdout=subprocess.PIPE if capture else None,
          stderr=subprocess.PIPE if capture else None,text=True,env=env,cwd=cwd,input=input)
def ctl(*args,check=True):
    return run("systemctl",*args,check=check)
def active(unit):
    return run("systemctl","is-active","--quiet",unit,check=False).returncode==0
def root():
    if os.geteuid()!=0:
        raise RuntimeError("run as root (sudo)")
@contextlib.contextmanager
def lock():
    root()
    fd=os.open("/run/lock/masi-english.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("another Masi operation is active")
        if (d.CONF/"recovery.json").exists():
            raise RuntimeError("interrupted maintenance: protected recovery.json must be reviewed before any new operation")
        yield
    finally:
        os.close(fd)
def assert_directory(path):
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise RuntimeError("unsafe path: "+str(path))
def owned():
    for path in (d.ROOT,d.CONF,d.DATA,d.BACKUPS):
        assert_directory(path)
    return OWNER.is_file() and not OWNER.is_symlink() and OWNER.read_text().strip()==d.MARKER
def assert_managed(path):
    if path.is_symlink() or (path.exists() and (not path.is_file() or not path.read_text().startswith(d.MARKER))):
        raise RuntimeError("existing file is not owned by Masi: "+str(path))
def check_cli():
    if d.CLI.exists() or d.CLI.is_symlink():
        if not d.CLI.is_symlink() or os.readlink(d.CLI)!="/opt/masi-english/current/scripts/ms":
            raise RuntimeError("existing ms command belongs to another program")
    for p in os.environ.get("PATH","").split(os.pathsep):
        other=Path(p)/"ms"
        if other!=d.CLI and other.exists():
            raise RuntimeError("another ms command is present: "+str(other))
def os_check():
    if sys.version_info<(3,11):
        raise RuntimeError("Python 3.11+ is required")
    values={}
    for line in Path("/etc/os-release").read_text().splitlines():
        if "=" in line:
            k,v=line.split("=",1)
            values[k]=v.strip('"')
    distro,version=values.get("ID"),values.get("VERSION_ID")
    supported={"debian":{"12","13"},"ubuntu":{"24.04","26.04"}}
    if version not in supported.get(distro,set()):
        raise RuntimeError(
            f"unsupported OS: {distro or 'unknown'} {version or 'unknown'}; "
            "supported OS: Debian 12/13 or Ubuntu 24.04/26.04 LTS"
        )
    if not Path("/run/systemd/system").is_dir():
        raise RuntimeError("systemd must be active")
def resolved(name):
    return sorted({x[4][0] for x in socket.getaddrinfo(name,None,type=socket.SOCK_STREAM)})
def check_dns(public,panel,ips):
    return {n:d.verify_dns(resolved(n),ips) for n in (public,panel)}
def check_public_ports():
    result=run("ss","-H","-ltnp",capture=True)
    backend=d.public_proxy(result.stdout)
    if backend and not active(backend):
        raise RuntimeError("public listener is not managed by the expected "+backend+" systemd service")
    return backend

def proxy_path(state):
    backend=state.get("proxy","nginx")
    if backend not in ("nginx","caddy"):
        raise RuntimeError("invalid saved reverse proxy")
    return caddy.FRAGMENT if backend=="caddy" else d.NGINX

def configure_proxy(state,content):
    if state.get("proxy","nginx")=="caddy":
        caddy.apply(sys.modules[__name__],content)
    else:
        configure_nginx(content)

def choose_proxy(detected):
    # No silent reuse, installation or switching of web servers.
    if not detected and active("caddy"):
        raise RuntimeError("Caddy is active without a recognized public listener; manual review required")
    options=detected if detected else "nginx" if shutil.which("nginx") else "nginx-install"
    try:
        with open("/dev/tty","r") as source, open("/dev/tty","w") as tty:
            tty.write("Detected public proxy: "+str(detected or "none")+"\n")
            tty.write("Type "+options+" to explicitly authorize this web server (anything else cancels): ")
            tty.flush()
            answer=source.readline().strip()
    except OSError:
        raise RuntimeError("interactive reverse proxy approval required; no changes made")
    if answer!=options:
        raise RuntimeError("reverse proxy not authorized; no changes made")
    return "nginx" if answer=="nginx-install" else answer

def effective_nginx():
    if not shutil.which("nginx"):
        return ""
    return run("nginx","-T",capture=True).stdout
def preflight(public,panel,ips,*,reuse=False,backend=None):
    root()
    os_check()
    check_cli()
    public,panel=d.domains(public,panel)
    is_ours=owned()
    if not is_ours:
        try:
            pwd.getpwnam(USER)
        except KeyError:
            pass
        else:
            raise RuntimeError("existing system user without ownership marker")
    retained=d.BACKUPS/".masi-retained"
    backup_ok=d.BACKUPS.is_dir() and not d.BACKUPS.is_symlink() and retained.is_file() and not retained.is_symlink() and retained.read_text().strip()==d.MARKER
    if not is_ours and (any(p.exists() or p.is_symlink() for p in (d.ROOT,d.CONF,d.DATA)) or (d.BACKUPS.exists() and not backup_ok)):
        raise RuntimeError("existing project paths without ownership marker; refusing to overwrite")
    if not is_ours and (caddy.FRAGMENT.exists() or caddy.FRAGMENT.is_symlink() or d.NGINX.exists() or d.NGINX.is_symlink() or any((d.UNIT/n).exists() or (d.UNIT/n).is_symlink() for n in NAMES)):
        raise RuntimeError("existing deployment files without ownership marker")
    assert_managed(d.NGINX)
    for n in NAMES:
        assert_managed(d.UNIT/n)
    detected=check_public_ports()
    if backend is not None and detected not in (None,backend):
        raise RuntimeError("public proxy owner differs from selected backend")
    if (backend or detected)=="caddy":
        caddy.preflight(sys.modules[__name__],[public,panel])
    else:
        collisions=d.nginx_conflicts(effective_nginx(),[public,panel])
        if collisions:
            raise RuntimeError("conflicting Nginx server_name: "+str(collisions))
    addresses=check_dns(public,panel,ips)
    if shutil.disk_usage("/opt" if Path("/opt").exists() else "/").free<MIN_FREE:
        raise RuntimeError("at least 1 GiB free disk space required")
    return addresses
def load_state():
    if not owned() or not STATE.is_file() or STATE.is_symlink():
        raise RuntimeError("no managed Masi installation")
    return json.loads(STATE.read_text())
def write_state(state):
    d.atomic_write(STATE,json.dumps(state,indent=2,ensure_ascii=False)+"\n")
def read_env():
    if ENV.is_symlink() or not ENV.is_file():
        raise RuntimeError("unsafe or missing environment")
    result={}
    for line in ENV.read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        key,value=line.split("=",1)
        if not re.fullmatch(r"MASI_[A-Z0-9_]+",key):
            raise ValueError("invalid environment key")
        values=shlex.split(value,posix=True)
        if len(values)!=1:
            raise ValueError("invalid environment value")
        result[key]=values[0]
    return result
def write_env(values):
    rows=[]
    for k,v in sorted(values.items()):
        if not re.fullmatch(r"MASI_[A-Z0-9_]+",k) or any(c in str(v) for c in ("\r","\n","\0")):
            raise ValueError("invalid environment")
        # Single quotes are literal in systemd EnvironmentFile, and concatenation
        # of quoted tokens is avoided by rejecting apostrophes in secret values.
        if "'" in str(v):
            raise ValueError("apostrophe is not supported in environment values")
        rows.append(k+"='"+str(v)+"'")
    d.atomic_write(ENV,"\n".join(rows)+"\n",0o600)
def ensure_dirs():
    first=not owned()
    if first:
        for path,mode in ((d.CONF,0o700),(d.ROOT,0o755),(d.DATA,0o750),(d.BACKUPS,0o700)):
            path.mkdir(mode=mode,exist_ok=(path==d.BACKUPS))
        d.atomic_write(OWNER,d.MARKER+"\n")
    for p in (d.ROOT/"releases",d.DATA/"acme",d.DATA/"acme/.well-known",d.DATA/"acme/.well-known/acme-challenge"):
        assert_directory(p)
        p.mkdir(mode=0o755,parents=True,exist_ok=True)
    try:
        account=pwd.getpwnam(USER)
        if first:
            raise RuntimeError("system user already exists without ownership record")
    except KeyError:
        run("useradd","--system","--user-group","--home-dir",str(d.DATA),"--shell","/usr/sbin/nologin",USER)
        account=pwd.getpwnam(USER)
    os.chown(d.DATA,account.pw_uid,account.pw_gid)
    # Nginx needs traverse/read access only to the dedicated ACME subtree.
    d.DATA.chmod(0o711)
def deps(backend):
    missing=[]
    packages=[("gpg","gnupg"),("curl","curl"),("openssl","openssl")]
    if backend=="nginx":
        packages.extend([("nginx","nginx"),("certbot","certbot")])
    for executable,package in packages:
        if not shutil.which(executable):
            missing.append(package)
    if run("dpkg-query","-W","-f=${Status}","python3-venv",capture=True,check=False).stdout.strip()!="install ok installed":
        missing.append("python3-venv")
    if missing:
        run("apt-get","update")
        run("apt-get","install","-y",*missing)
    if backend=="nginx" and not active("nginx"):
        ctl("start","nginx")
def stage(archive,checksum):
    archive=Path(archive).resolve(strict=True)
    d.verify_digest(archive,checksum)
    releases=d.ROOT/"releases"
    with tempfile.TemporaryDirectory(prefix=".stage-",dir=releases) as tmp:
        tmp=Path(tmp)
        d.extract_checked(archive,tmp,strip_root=True)
        version=(tmp/"VERSION").read_text().strip()
        if not d.VERSION_RE.fullmatch("v"+version):
            raise RuntimeError("installer only accepts a stable versioned release")
        for p in ("manage.py","requirements.txt","masi/wsgi.py","scripts/ms"):
            if not (tmp/p).is_file():
                raise RuntimeError("incomplete release bundle")
        dest=releases/(version+"-"+checksum[:12])
        if dest.exists():
            if dest.is_symlink() or not (dest/"bundle.tar.gz").is_file() or d.digest(dest/"bundle.tar.gz")!=checksum or not (dest/".venv/bin/gunicorn").is_file():
                raise RuntimeError("existing release directory is inconsistent")
            return dest,version
        account=pwd.getpwnam(USER)
        os.chown(tmp,account.pw_uid,account.pw_gid)
        tmp.chmod(0o755)
        run(runuser_path(),"-u",USER,"--","/usr/bin/python3","-m","venv",str(tmp/".venv"))
        run(runuser_path(),"-u",USER,"--",str(tmp/".venv/bin/python"),"-m","pip","install","--disable-pip-version-check","-r",str(tmp/"requirements.txt"))
        shutil.copyfile(archive,tmp/"bundle.tar.gz")
        (tmp/"bundle.tar.gz").chmod(0o644)
        # venv scripts encode the build path. Move first, then rebuild the
        # console-script shebangs in the final location before activation.
        tmp.rename(dest)
        try:
            for script in (dest/".venv/bin").iterdir():
                if script.is_symlink() or not script.is_file():
                    continue
                with script.open("rb") as f:
                    first=f.readline(4096)
                if first.startswith(b"#!") and str(tmp).encode() in first:
                    raw=script.read_bytes()
                    script.write_bytes(raw.replace(str(tmp).encode(),str(dest).encode(),1))
            for folder,dirs,files in os.walk(dest,followlinks=False):
                os.chown(folder,0,0)
                for name in dirs+files:
                    p=Path(folder)/name
                    if p.is_symlink():
                        os.lchown(p,0,0)
                    else:
                        os.chown(p,0,0)
                        p.chmod(p.stat().st_mode&~0o022)
        except BaseException:
            shutil.rmtree(dest)
            raise
        return dest,version
def switch(dest):
    if dest.parent!=d.ROOT/"releases" or dest.is_symlink() or not dest.is_dir():
        raise RuntimeError("invalid release directory")
    if CURRENT.exists() and not CURRENT.is_symlink():
        raise RuntimeError("current is not a project symlink")
    temp=d.ROOT/(".current-"+secrets.token_hex(6))
    temp.symlink_to(dest)
    os.replace(temp,CURRENT)
def runuser_path():
    # Use a fixed trusted administrative path even with the restricted app PATH.
    for path in ("/usr/sbin/runuser","/sbin/runuser","/usr/bin/runuser"):
        if os.path.isfile(path) and os.access(path,os.X_OK):
            return path
    raise RuntimeError("runuser is missing; install the distribution util-linux package")

def app_run(dest,*args,values=None,capture=False):
    values=read_env() if values is None else values
    env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8",**values}
    return run(runuser_path(),"--preserve-environment","-u",USER,"--",str(dest/".venv/bin/python"),*args,env=env,cwd=dest,capture=capture)
def configure_nginx(content):
    assert_managed(d.NGINX)
    previous=d.NGINX.read_bytes() if d.NGINX.exists() else None
    try:
        if content is None:
            d.NGINX.unlink(missing_ok=True)
        else:
            d.atomic_write(d.NGINX,content,0o644)
        run("nginx","-t")
        if content is not None and "# configuration file "+str(d.NGINX)+":" not in effective_nginx():
            raise RuntimeError("the existing Nginx does not include conf.d")
        ctl("reload","nginx")
    except BaseException:
        if previous is None:
            d.NGINX.unlink(missing_ok=True)
        else:
            d.atomic_write(d.NGINX,previous,0o644)
        run("nginx","-t")
        ctl("reload","nginx")
        raise
def config(state,cert=True,maintenance=False,retired=()):
    if state.get("proxy","nginx")=="caddy":
        return caddy.render(state,maintenance=maintenance,retired=retired)
    return d.nginx_config(state["public"],state["panel"],state["port"],state["cert"] if cert else None,
        ipv6=state["ipv6"],maintenance=maintenance,redirects=state.get("redirects",[]) if cert else [])
def stop(*,strict=True):
    for n in (*CRYPTO_UNITS,"masi-english-notify.timer","masi-english-notify.service","masi-english.socket","masi-english.service"):
        if n not in CRYPTO_UNITS or (d.UNIT/n).exists():
            ctl("stop",n,check=False)
    if strict and any(active(n) for n in (*NAMES,*CRYPTO_UNITS)):
        raise RuntimeError("Masi units did not stop; refusing to copy or mutate live data")
def unit_files(port):
    for name,value in d.units(port).items():
        assert_managed(d.UNIT/name)
        d.atomic_write(d.UNIT/name,value,0o644)
    ctl("daemon-reload")
def bind_port(preferred=None):
    candidates=list(range(18080,18181))
    if preferred in candidates:
        candidates.remove(preferred)
        candidates.insert(0,preferred)
    for port in candidates:
        probe=socket.socket()
        try:
            probe.bind(("127.0.0.1",port))
        except OSError:
            continue
        finally:
            probe.close()
        unit_files(port)
        # systemd socket activation owns the successful bind before Gunicorn starts.
        if run("systemctl","start","masi-english.socket",check=False).returncode==0:
            return port
        ctl("stop","masi-english.socket",check=False)
        ctl("reset-failed","masi-english.socket",check=False)
    raise RuntimeError("no usable internal port in 18080–18180")
def health(state,tls=False):
    for host in (state["public"],state["panel"]):
        ok=False
        for _ in range(60 if tls and state.get("proxy")=="caddy" else 10):
            if tls:
                args=("curl","--noproxy","*","-fsS","--max-time","5","--resolve",host+":443:127.0.0.1","https://"+host+"/healthz")
            else:
                args=("curl","--noproxy","*","-fsS","--max-time","5","-H","Host: "+host,"-H","X-Forwarded-Proto: https","http://127.0.0.1:"+str(state["port"])+"/healthz")
            r=run(*args,capture=True,check=False)
            try:
                ok=r.returncode==0 and json.loads(r.stdout).get("status")=="ok"
            except ValueError:
                ok=False
            if ok:
                break
            time.sleep(1)
        if not ok:
            raise RuntimeError("health check failed for "+host)
def issue_cert(state):
    rootpath=d.DATA/"acme"
    token=secrets.token_hex(16)
    challenge=rootpath/".well-known/acme-challenge"/token
    challenge.write_text(token)
    challenge.chmod(0o644)
    try:
        for host in (state["public"],state["panel"]):
            # Nginx reload is asynchronous; wait for its new workers to serve the token.
            for _ in range(10):
                r=run("curl","--noproxy","*","-fsS","--max-time","5","--resolve",host+":80:127.0.0.1","http://"+host+"/.well-known/acme-challenge/"+token,capture=True,check=False)
                if r.returncode==0 and r.stdout==token:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("ACME webroot check failed for "+host)
        run("certbot","certonly","--webroot","-w",str(rootpath),"--cert-name",state["cert"],
            "-d",state["public"],"-d",state["panel"],"--non-interactive","--agree-tos","-m",state["email"],"--keep-until-expiring")
        for name in ("fullchain.pem","privkey.pem"):
            if not (Path(d.cert_path(state["cert"]))/name).is_file():
                raise RuntimeError("certificate files missing")
    finally:
        challenge.unlink(missing_ok=True)
def install(args):
    with lock():
        public,panel=d.domains(args.public,args.panel)
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",args.email):
            raise ValueError("valid ACME email required")
        d.verify_digest(args.archive,args.sha256)
        current=load_state() if owned() and STATE.exists() else None
        if current and current.get("phase")=="active":
            if (current["public"],current["panel"])!=(public,panel):
                raise RuntimeError("already installed; use a domain migration when supported")
            status()
            return
        if current and (current["public"],current["panel"])!=(public,panel):
            raise RuntimeError("retry the incomplete installation with its original domains")
        detected=check_public_ports()
        addresses=preflight(public,panel,args.ip,backend=detected)
        if args.check:
            print(json.dumps({"dns":addresses,"preflight":"ok","no_changes":True,"detected_proxy":detected},ensure_ascii=False))
            return
        # A development VERSION is never allowed to mutate the host. Read the
        # verified bundle into a temporary directory before installing dependencies.
        with tempfile.TemporaryDirectory() as tmp:
            d.extract_checked(args.archive,tmp,strip_root=True)
            version=(Path(tmp)/"VERSION").read_text().strip()
            if not d.VERSION_RE.fullmatch("v"+version):
                raise RuntimeError("stable Release required; development installer cannot be applied")
        backend=choose_proxy(detected)
        if check_public_ports()!=detected:
            raise RuntimeError("public port ownership changed during approval; retry preflight")
        if current and current.get("proxy","nginx")!=backend:
            raise RuntimeError("retry with the originally selected proxy")
        deps(backend)
        ensure_dirs()
        state={"phase":"installing","proxy":backend,"public":public,"panel":panel,"email":args.email,"ips":args.ip,
               "ipv6":any(ipaddress.ip_address(x).version==6 for x in args.ip),
               "port":current["port"] if current else 18080,"cert":d.cert_name(public,panel),
               "version":version,"sha256":args.sha256.lower(),"redirects":[]}
        write_state(state)
        path=proxy_path(state)
        old_conf=path.read_bytes() if path.exists() else None
        proxy_changed=False
        try:
            if ENV.exists():
                values=read_env()
                if (values.get("MASI_PUBLIC_HOST"),values.get("MASI_PANEL_HOST"))!=(public,panel):
                    raise RuntimeError("existing environment domains differ")
            else:
                values={"MASI_PUBLIC_HOST":public,"MASI_PANEL_HOST":panel,"MASI_DATA_DIR":str(d.DATA),
                        "MASI_SECRET_KEY":secrets.token_urlsafe(64),"MASI_SMTP_ENABLED":"0",
                        "MASI_NOTIFICATIONS_ENABLED":"0","MASI_FROM_EMAIL":"support@"+public,
                        "MASI_ORDER_HOLDS_ENABLED":"0","MASI_PAYPAL_SANDBOX_ENABLED":"0",
                        "MASI_TON_TESTNET_ENABLED":"0","MASI_LEGACY_DIRECT_BOOKINGS_ENABLED":"0"}
                write_env(values)
            dest,version=stage(args.archive,args.sha256.lower())
            state.update(release=dest.name,version=version)
            write_state(state)
            app_run(dest,"manage.py","check","--deploy",values=values)
            app_run(dest,"manage.py","migrate","--noinput",values=values)
            switch(dest)
            stop()
            state["port"]=bind_port(state["port"])
            write_state(state)
            ctl("start","masi-english.service")
            health(state)
            proxy_changed=True
            if backend=="nginx":
                configure_proxy(state,config(state,cert=False))
                issue_cert(state)
            configure_proxy(state,config(state))
            health(state,tls=True)
            check_cli()
            if not d.CLI.is_symlink():
                d.CLI.symlink_to("/opt/masi-english/current/scripts/ms")
            ctl("enable","masi-english.socket","masi-english-notify.timer")
            ctl("start","masi-english-notify.timer")
            state["phase"]="active"
            write_state(state)
            print("Installation completed. Create the teacher account using ms teacher.")
            status()
        except BaseException:
            stop(strict=False)
            ctl("disable","masi-english.socket","masi-english-notify.timer",check=False)
            if proxy_changed:
                configure_proxy(state,old_conf)
            state["phase"]="failed"
            write_state(state)
            raise
def status():
    state=load_state()
    print(json.dumps({k:state.get(k) for k in ("phase","version","public","panel","port","proxy")},ensure_ascii=False,indent=2))
    print("socket:",active("masi-english.socket"),"service:",active("masi-english.service"))
def backup_password():
    password=getpass.getpass("Backup encryption passphrase: ")
    if len(password)<16 or "\n" in password or "\r" in password or password!=getpass.getpass("Repeat passphrase: "):
        raise RuntimeError("matching passphrases of at least 16 characters required")
    return password

def backup_locked(state,password=None,*,recipient_key=None,fingerprint=None):
    # Existing ms backup and pre-restore safety backup use the same path.
    from . import backup as b,maintenance as m
    if state.get("phase")!="active":
        raise RuntimeError("active installation required")
    m.check_space()
    if shutil.disk_usage(d.BACKUPS).free<MIN_FREE+4*m.size(d.DATA):
        raise RuntimeError("insufficient backup space")
    stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-"+secrets.token_hex(3)
    dest=d.BACKUPS/("masi-"+stamp+".tar.gz.gpg")
    timer=active("masi-english-notify.timer")
    crypto_timer=active(CRYPTO_UNITS[0])
    resumed=False
    def resume():
        ctl("start","masi-english.socket","masi-english.service")
        health(state)
        if timer:
            ctl("start","masi-english-notify.timer")
        if crypto_timer:
            ctl("start",CRYPTO_UNITS[0])
    try:
        # Stop ingress-triggered socket activation and notification writes.
        stop()
        captured_at=datetime.now(timezone.utc).isoformat()
        with tempfile.TemporaryDirectory(dir=d.BACKUPS) as tmp:
            tmp=Path(tmp)
            content=tmp/"snapshot";content.mkdir(mode=0o700)
            data=content/"data";data.mkdir(mode=0o700)
            databases=b.copy_snapshot(d.DATA,data)
            for src,name in ((STATE,"state.json"),(proxy_path(state),"proxy.conf"),(CURRENT/"bundle.tar.gz","bundle.tar.gz")):
                shutil.copyfile(src,content/name)
            units=content/"units";units.mkdir(mode=0o700)
            for n in NAMES:
                assert_managed(d.UNIT/n)
                shutil.copyfile(d.UNIT/n,units/n)
            manifest=b.build_manifest(content,state,read_env(),databases,captured_at)
            resume()
            resumed=True
            tar=tmp/"snapshot.tar.gz"
            with tarfile.open(tar,"w:gz") as f:
                f.add(content,arcname="snapshot")
            pending=tmp/"encrypted.gpg"
            out=tmp/"verify";out.mkdir()
            d.extract_checked(tar,out,strip_root=True,limit=b.MAX_BYTES)
            b.verify_manifest(out)
            if recipient_key is not None:
                encrypt_public(tar,pending,recipient_key,fingerprint)
                # The recovery private key deliberately does not reside on the VPS.
                decrypted=False
            else:
                if not password or len(password)<16 or "\n" in password or "\r" in password:
                    raise ValueError("valid backup passphrase required")
                with isolated_keyring() as gpg:
                    result=run(*gpg,"--no-symkey-cache","--pinentry-mode","loopback","--passphrase-fd","0","--status-fd","1","--symmetric","--force-aead","--aead-algo","OCB","--cipher-algo","AES256","--s2k-mode","3","--s2k-digest-algo","SHA256","--output",pending,tar,input=password+"\n",capture=True)
                    require_aead_encryption(result)
                verified=tmp/"verify.tar.gz"
                if decrypt_backup(pending,verified,password)!="aead":
                    raise RuntimeError("AEAD backup encryption not confirmed")
                if d.digest(tar)!=d.digest(verified):
                    raise RuntimeError("encrypted archive verification failed")
                decrypted=True
            pending.chmod(0o600)
            checksum=d.digest(pending)
            os.replace(pending,dest)
            d.atomic_write(Path(str(dest)+".sha256"),checksum+"  "+dest.name+"\n")
            report={"path":str(dest),"bytes":dest.stat().st_size,"sha256":checksum,
                    "captured_at":captured_at,"format":b.FORMAT,"archive_structure_verified":True,"archive_decryption_verified":decrypted,
                    "source_commit":manifest["source_commit"],"restore_tested":False}
            print(json.dumps(report,ensure_ascii=False))
            return report
    except BaseException:
        dest.unlink(missing_ok=True)
        Path(str(dest)+".sha256").unlink(missing_ok=True)
        raise
    finally:
        if not resumed:
            resume()

def private_file(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_uid!=0 or path.stat().st_mode&0o077:
        raise ValueError("root-private regular file (0600) required")
    return path

@contextlib.contextmanager
def isolated_keyring():
    with tempfile.TemporaryDirectory(prefix="masi-gpg-",dir="/run") as tmp:
        try:
            yield ("gpg","--no-options","--homedir",tmp,"--batch","--no-tty")
        finally:
            # Remove transient key material even if the operation fails.
            run("gpgconf","--homedir",tmp,"--kill","gpg-agent",check=False,capture=True)

def encrypt_public(plain,archive,recipient_key,fingerprint):
    if not isinstance(fingerprint,str) or not re.fullmatch(r"[A-Fa-f0-9]{40}|[A-Fa-f0-9]{64}",fingerprint):
        raise ValueError("full verified public key fingerprint required")
    fingerprint=fingerprint.upper()
    key=private_file(recipient_key)
    with isolated_keyring() as gpg:
        run(*gpg,"--import",key,capture=True)
        secret=run(*gpg,"--with-colons","--list-secret-keys",capture=True).stdout
        if any(line.startswith(("sec:","ssb:")) for line in secret.splitlines()):
            raise ValueError("only a public recovery key may be imported on the source VPS")
        listing=run(*gpg,"--with-colons","--fingerprint","--list-keys",capture=True).stdout
        primary=[]
        next_fpr=False
        for line in listing.splitlines():
            fields=line.split(":")
            if fields[0]=="pub":
                next_fpr=True
            elif fields[0]=="fpr" and next_fpr:
                primary.append(fields[9])
                next_fpr=False
        if primary!=[fingerprint]:
            raise ValueError("recovery key fingerprint mismatch or multiple keys")
        result=run(*gpg,"--status-fd","1","--trust-model","always","--force-aead","--aead-algo","OCB","--cipher-algo","AES256","--recipient",fingerprint,"--encrypt","--output",archive,plain,capture=True)
        require_aead_encryption(result)
        if not Path(archive).stat().st_size:
            raise RuntimeError("public key encryption failed")

def require_aead_encryption(result):
    lines=result.stdout.splitlines()
    if "[GNUPG:] BEGIN_ENCRYPTION 0 9 2" not in lines or "[GNUPG:] END_ENCRYPTION" not in lines:
        raise RuntimeError("GnuPG AES256-OCB authenticated encryption not available; no backup published")

def decrypt_backup(archive,plain,password,private_key=None):
    if "\n" in password or "\r" in password:
        raise ValueError("invalid passphrase")
    def decrypt(gpg):
        result=run(*gpg,"--no-symkey-cache","--pinentry-mode","loopback","--passphrase-fd","0","--status-fd","1","--decrypt","--output",plain,archive,input=password+"\n",capture=True)
        lines=result.stdout.splitlines()
        if "[GNUPG:] DECRYPTION_OKAY" not in lines or "[GNUPG:] GOODMDC" not in lines:
            Path(plain).unlink(missing_ok=True)
            raise RuntimeError("backup authentication failed")
        return "aead" if "[GNUPG:] DECRYPTION_INFO 0 9 2" in lines else "legacy-mdc"
    with isolated_keyring() as gpg:
        if private_key is not None:
            try:
                run(*gpg,"--pinentry-mode","loopback","--passphrase-fd","0","--import",private_file(private_key),input=password+"\n",capture=True)
            except subprocess.CalledProcessError:
                raise RuntimeError("offline recovery key import failed") from None
        try:
            return decrypt(gpg)
        except subprocess.CalledProcessError:
            Path(plain).unlink(missing_ok=True)
            raise RuntimeError("backup decryption failed; check archive and recovery key") from None

def backup(args=None):
    with lock():
        state=load_state()
        key=getattr(args,"recipient_key",None)
        fingerprint=getattr(args,"fingerprint",None)
        if bool(key)!=bool(fingerprint):
            raise ValueError("--recipient-key and --fingerprint must be supplied together")
        return backup_locked(state,recipient_key=key,fingerprint=fingerprint) if key else backup_locked(state,backup_password())

def backup_parts(args):
    with lock():
        from . import backup as b
        archive=Path(args.archive).resolve(strict=True)
        if not archive.name.endswith(".tar.gz.gpg"):
            raise ValueError("encrypted Masi archive required")
        d.verify_digest(archive,args.sha256)
        directory=Path(args.directory)
        directory.mkdir(mode=0o700)
        try:
            result=b.split_archive(archive,directory)
            print(json.dumps(result,ensure_ascii=False))
        except BaseException:
            shutil.rmtree(directory)
            raise
def teacher():
    with lock():
        load_state()
        app_run(CURRENT,"-m","masi.teacher_operator","create")
def teacher_repair():
    with lock():
        load_state()
        app_run(CURRENT,"-m","masi.teacher_operator","repair")
def restart():
    with lock():
        state=load_state()
        ctl("restart","masi-english.service")
        health(state)
def renew():
    with lock():
        state=load_state()
        if state.get("proxy","nginx")=="caddy":
            caddy.service_check(sys.modules[__name__])
            health(state,tls=True)
            print("Caddy manages automatic certificate renewal; both HTTPS hosts passed health checks.")
            return
        run("certbot","renew","--cert-name",state["cert"],"--quiet")
        run("nginx","-t")
        ctl("reload","nginx")
        health(state,tls=True)
def menu():
    options={"1":status,"2":restart,"3":backup,"4":teacher,"5":renew,"6":lambda:run("journalctl","-u","masi-english.service","-u","masi-english-notify.service","-n","100","--no-pager")}
    print("Masi English — منوی توسعه‌ای\n1) وضعیت\n2) راه‌اندازی مجدد\n3) بکاپ رمزگذاری‌شده\n4) ساخت حساب مدرس\n5) تمدید گواهی\n6) مشاهده لاگ\n0) خروج")
    print("7) آپدیت پایدار\n8) تغییر دامنه\n9) بازیابی بکاپ\n10) حذف پروژه")
    choice=input("انتخاب: ").strip()
    if choice in options:
        options[choice]()
    elif choice=="7":
        main(["update"])
    elif choice=="8":
        main(["domain","--public",input("دامنه سایت: "),"--panel",input("دامنه پنل: "),"--ip",input("IP عمومی: ")])
    elif choice=="9":
        main(["restore",input("مسیر بکاپ: "),"--sha256",input("SHA-256: ")])
    elif choice=="10":
        main(["uninstall"])
def crypto_monitor_enable():
    """Install the read-only scanner timer, not the payment switch."""
    with lock():
        state=load_state()
        if state.get("phase")!="active":
            raise RuntimeError("active installation required")
        from . import crypto_operator
        crypto_operator.install(sys.modules[__name__])
        print("Read-only BSC monitor installed. Payment remains controlled by owner settings.")

def crypto_monitor_status():
    load_state()
    app_run(CURRENT,"-m","masi.crypto_operator")

def main(argv=None):
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="command",required=True)
    i=sub.add_parser("install")
    i.add_argument("--archive",required=True)
    i.add_argument("--sha256",required=True)
    i.add_argument("--public",default="masienglish.ir")
    i.add_argument("--panel",default="panel.masienglish.ir")
    i.add_argument("--email",required=True)
    i.add_argument("--ip",action="append",required=True)
    i.add_argument("--check",action="store_true")
    u=sub.add_parser("update")
    u.add_argument("--tag")
    u.add_argument("--sha256")
    dm=sub.add_parser("domain")
    dm.add_argument("--public",required=True)
    dm.add_argument("--panel",required=True)
    dm.add_argument("--ip",action="append",required=True)
    rs=sub.add_parser("restore")
    rs.add_argument("archive")
    rs.add_argument("--sha256",required=True)
    rs.add_argument("--secrets-file",help="Root-private offline copy of original environment (format 2)")
    rs.add_argument("--private-key",help="Offline private recovery key; import only into temporary keyring")
    bk=sub.add_parser("backup")
    bk.add_argument("--recipient-key")
    bk.add_argument("--fingerprint")
    parts=sub.add_parser("backup-parts")
    parts.add_argument("archive")
    parts.add_argument("--sha256",required=True)
    parts.add_argument("--directory",required=True)
    bc=sub.add_parser("backup-config")
    bc.add_argument("--recipient-key",required=True)
    bc.add_argument("--fingerprint",required=True)
    bc.add_argument("--browser",action="store_true",help="Authorize initial private destination without entering a token")
    bc.add_argument("--chat-id",type=int,help="Owner-controlled positive private chat ID for --browser")
    sub.add_parser("backup-tick")
    sub.add_parser("uninstall")
    for name in ("menu","status","restart","teacher","renew","logs","mail-status","mail-enable","teacher-repair","crypto-monitor-enable","crypto-monitor-status"):
        sub.add_parser(name)
    args=parser.parse_args(argv)
    try:
        root()
        if args.command=="install":
            install(args)
        elif args.command in ("update","domain","restore","uninstall"):
            from . import maintenance
            getattr(maintenance,args.command)(args)
        elif args.command=="backup":
            backup(args)
        elif args.command=="backup-parts":
            backup_parts(args)
        elif args.command in ("backup-config","backup-tick"):
            from . import backup_worker
            if args.command=="backup-config":
                if args.browser != (args.chat_id is not None):
                    raise ValueError("--browser and --chat-id must be used together")
                backup_worker.setup(args)
            else:
                backup_worker.tick()
        elif args.command=="crypto-monitor-enable":
            crypto_monitor_enable()
        elif args.command=="crypto-monitor-status":
            crypto_monitor_status()
        elif args.command=="teacher-repair":
            teacher_repair()
        elif args.command=="mail-status":
            load_state()
            app_run(CURRENT,"-m","masi.mail_operator","status")
        elif args.command=="mail-enable":
            with lock():
                load_state()
                values=read_env()
                values["MASI_SMTP_ENABLED"]="1"
                values["MASI_NOTIFICATIONS_ENABLED"]="1"
                # Validate candidate settings without sending anything.
                app_run(CURRENT,"-m","masi.mail_operator","validate",values=values)
                write_env(values)
                ctl("restart","masi-english.service")
                ctl("start","masi-english-notify.timer")
                print("Mail enabled. SMTP acceptance is not mailbox delivery.")
        elif args.command=="logs":
            run("journalctl","-u","masi-english.service","-u","masi-english-notify.service","-n","100","--no-pager")
        else:
            globals()[args.command]()
        return 0
    except (ValueError,RuntimeError,OSError,subprocess.CalledProcessError) as exc:
        # Never include environment values or secrets in failure output.
        if isinstance(exc,subprocess.CalledProcessError):
            print("Masi operation failed: external command returned "+str(exc.returncode),file=sys.stderr)
        else:
            print("Masi operation failed: "+str(exc),file=sys.stderr)
        return 1
if __name__=="__main__":
    raise SystemExit(main())
