"""Pure deployment helpers: no root commands, no network, no host mutations."""
import fnmatch
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path,PurePosixPath
import re
import shlex
import tarfile
import tempfile

MARKER="# Managed exclusively by Masi English (masi-english)"
REPO="officialdarvish/calender"
ROOT=Path("/opt/masi-english")
CONF=Path("/etc/masi-english")
DATA=Path("/var/lib/masi-english")
NGINX=Path("/etc/nginx/conf.d/masi-english.conf")
BACKUPS=Path("/var/backups/masi-english")
CLI=Path("/usr/local/bin/ms")
UNIT=Path("/etc/systemd/system")
VERSION_RE=re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+\Z")

def hostname(value):
    if not isinstance(value,str):
        raise ValueError("invalid hostname")
    value=value.lower().rstrip(".")
    if len(value)>253 or "." not in value or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",label) for label in value.split(".")):
        raise ValueError("invalid DNS hostname")
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return value
    raise ValueError("DNS hostname required")

def domains(public,panel):
    a,b=hostname(public),hostname(panel)
    if a==b:
        raise ValueError("public and panel domains must differ")
    return a,b

def cert_name(public,panel):
    a,b=domains(public,panel)
    return "masi-english-"+hashlib.sha256((a+"\0"+b).encode()).hexdigest()[:16]

def cert_path(cert):
    if not re.fullmatch(r"masi-english-[a-f0-9]{16}",cert):
        raise ValueError("invalid project certificate")
    return "/etc/letsencrypt/live/"+cert

def port_ok(port):
    if type(port) is not int or not 18080<=port<=18180:
        raise ValueError("invalid internal port")
    return port

def verify_dns(resolved,expected):
    allowed={str(ipaddress.ip_address(x)) for x in expected}
    actual={str(ipaddress.ip_address(x)) for x in resolved}
    if not allowed or not actual or not actual<=allowed:
        raise ValueError("DNS does not match the operator-confirmed IP addresses")
    return sorted(actual)

def public_proxy(output):
    owners=set()
    found=False
    for line in output.splitlines():
        p=line.split()
        if len(p)<5 or not re.search(r":(?:80|443)$",p[3]):
            continue
        found=True
        names=re.findall(r'\("([^"]+)"',line)
        if not names or any(x not in ("nginx","caddy") for x in names):
            raise RuntimeError("unrecognized public port owner; refusing changes")
        owners.update(names)
    if len(owners)>1:
        raise RuntimeError("mixed public port owners; refusing changes")
    return next(iter(owners)) if found else None

def conflicting_listeners(output):
    conflicts=[]
    for line in output.splitlines():
        p=line.split()
        if len(p)<5:
            continue
        if not re.search(r":(?:80|443)$",p[3]):
            continue
        owners=re.findall(r'\("([^"]+)"',line)
        if not owners or any(x!="nginx" for x in owners):
            conflicts.append(line)
    return conflicts

def matches_name(pattern,name):
    pattern=pattern.lower().rstrip(".")
    if pattern.startswith("~") or pattern.startswith("$"):
        # PCRE/variables cannot be proven safe by this parser. Stop rather than collide.
        return True
    if pattern.startswith("."):
        return name==pattern[1:] or name.endswith(pattern)
    if "*" in pattern:
        return fnmatch.fnmatchcase(name,pattern)
    return name==pattern

def nginx_conflicts(dump,names,owned=str(NGINX)):
    names=[hostname(n) for n in names]
    conflicts=[]
    path=""
    section=[]
    def inspect(path,lines):
        if path==owned:
            return
        lex=shlex.shlex("\n".join(lines),posix=True,punctuation_chars=";{}")
        lex.whitespace_split=True
        tokens=list(lex)
        for i,t in enumerate(tokens):
            if t!="server_name":
                continue
            for token in tokens[i+1:]:
                # shlex can combine punctuation, e.g. ";}".
                if any(c in token for c in ";{}"):
                    if not token.startswith((";","{","}")):
                        token=token.split(";")[0]
                        if token and any(matches_name(token,n) for n in names):
                            conflicts.append((path,token))
                    break
                if any(matches_name(token,n) for n in names):
                    conflicts.append((path,token))
    for line in dump.splitlines():
        m=re.fullmatch(r"# configuration file (.+):",line)
        if m:
            inspect(path,section)
            path=m.group(1)
            section=[]
        else:
            section.append(line)
    inspect(path,section)
    return conflicts

def nginx_config(public,panel,port,cert=None,*,ipv6=False,maintenance=False,redirects=(),challenge_only=(),maintenance_hosts=()):
    public,panel=domains(public,panel)
    port=port_ok(port)
    used={public,panel}
    acme="    location ^~ /.well-known/acme-challenge/ { root /var/lib/masi-english/acme; try_files $uri =404; }"
    http_listen="    listen 80;"+("\n    listen [::]:80;" if ipv6 else "")
    https_listen="    listen 443 ssl;"+("\n    listen [::]:443 ssl;" if ipv6 else "")
    out=[MARKER]
    def http(name,target=None):
        out.extend(["server {",http_listen,"    server_name "+name+";",acme,
                    "    location / { "+("return 301 https://"+target+"$request_uri;" if target else "return 503;")+" }","}"])
    def https(name,cert,target=None):
        p=cert_path(cert)
        out.extend(["server {",https_listen,"    server_name "+name+";",
                    "    ssl_certificate "+p+"/fullchain.pem;",
                    "    ssl_certificate_key "+p+"/privkey.pem;",
                    "    ssl_protocols TLSv1.2 TLSv1.3;",
                    "    client_max_body_size 1m;"])
        if target:
            out.append("    location / { return 301 https://"+target+"$request_uri; }")
        elif maintenance:
            out.extend(["    location / { return 503; }",
                        "    location = /healthz {",
                        "        proxy_pass http://127.0.0.1:"+str(port)+";",
                        "        proxy_set_header Host $host;",
                        "        proxy_set_header X-Forwarded-Proto https;",
                        "    }"])
        else:
            out.extend(["    location / {","        proxy_pass http://127.0.0.1:"+str(port)+";",
                        "        proxy_http_version 1.1;","        proxy_set_header Host $host;",
                        "        proxy_set_header X-Forwarded-Proto https;",
                        "        proxy_set_header X-Real-IP $remote_addr;",
                        "        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
                        "        proxy_connect_timeout 5s;","        proxy_read_timeout 60s;","    }"])
        out.append("}")
    for name in (public,panel):
        http(name,name if cert else None)
        if cert:
            https(name,cert)
    for old,target,old_cert in redirects:
        old,target=hostname(old),hostname(target)
        if old in used or target not in (public,panel):
            raise ValueError("invalid redirect")
        used.add(old)
        http(old,target)
        https(old,old_cert,target)
    for name,old_cert in maintenance_hosts:
        name=hostname(name)
        if name in used or not maintenance:
            raise ValueError("invalid maintenance host")
        used.add(name)
        http(name)
        https(name,old_cert)
    for name in challenge_only:
        name=hostname(name)
        if name not in used:
            http(name)
            used.add(name)
    return "\n".join(out)+"\n"

def units(port):
    port_ok(port)
    return {
      "masi-english.socket": MARKER+f"""
[Unit]
Description=Masi English loopback socket
[Socket]
ListenStream=127.0.0.1:{port}
NoDelay=true
Service=masi-english.service
[Install]
WantedBy=sockets.target
""",
      "masi-english.service": MARKER+f"""
[Unit]
Description=Masi English Gunicorn
Requires=masi-english.socket
After=network.target masi-english.socket
[Service]
Type=notify
NotifyAccess=main
Sockets=masi-english.socket
User=masi-english
Group=masi-english
WorkingDirectory=/opt/masi-english/current
EnvironmentFile=/etc/masi-english/env
ExecStart=/opt/masi-english/current/.venv/bin/gunicorn --workers 2 --bind 127.0.0.1:{port} --timeout 45 masi.wsgi:application
Restart=on-failure
TimeoutStartSec=45
NoNewPrivileges=true
PrivateTmp=true
PrivateDevices=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/masi-english
UMask=0077
""",
      "masi-english-notify.service":MARKER+"""
[Unit]
Description=Masi English durable notification worker
[Service]
Type=oneshot
User=masi-english
Group=masi-english
WorkingDirectory=/opt/masi-english/current
EnvironmentFile=/etc/masi-english/env
ExecStart=/opt/masi-english/current/.venv/bin/python -m masi.notify_tick
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/masi-english
UMask=0077
""",
      "masi-english-notify.timer":MARKER+"""
[Unit]
Description=Masi English notification tick
[Timer]
OnCalendar=*-*-* *:*:00
Persistent=true
Unit=masi-english-notify.service
[Install]
WantedBy=timers.target
"""
    }

def atomic_write(path,content,mode=0o600):
    path=Path(path)
    if path.is_symlink():
        raise ValueError("refusing symlink target")
    raw=content.encode() if isinstance(content,str) else content
    fd,tmp=tempfile.mkstemp(prefix=".masi-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchmod(f.fileno(),mode)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
        directory=os.open(path.parent,os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def digest(path):
    with open(path,"rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def verify_digest(path,expected):
    if not isinstance(expected,str) or not re.fullmatch(r"[0-9a-fA-F]{64}",expected):
        raise ValueError("a pinned SHA-256 is required")
    if not hmac.compare_digest(digest(path),expected.lower()):
        raise ValueError("SHA-256 mismatch")

def extract_checked(archive,destination,*,strip_root=False,limit=250*1024*1024):
    dest=Path(destination)
    if not dest.is_dir() or any(dest.iterdir()):
        raise ValueError("empty destination required")
    seen=set()
    root=None
    total=0
    with tarfile.open(archive,"r:*") as t:
        for index,m in enumerate(t):
            p=PurePosixPath(m.name)
            if index>20000 or p.is_absolute() or ".." in p.parts or not p.parts or "\\" in m.name:
                raise ValueError("unsafe archive path")
            if not (m.isfile() or m.isdir()):
                raise ValueError("archive links and special files are forbidden")
            parts=p.parts
            if strip_root:
                if root is None:
                    root=parts[0]
                if parts[0]!=root:
                    raise ValueError("multiple archive roots")
                parts=parts[1:]
                if not parts:
                    if not m.isdir():
                        raise ValueError("archive root must be a directory")
                    continue
            target=dest.joinpath(*parts)
            if target in seen:
                raise ValueError("duplicate archive member")
            seen.add(target)
            if m.isdir():
                target.mkdir(parents=True,exist_ok=True)
                continue
            total+=m.size
            if total>limit:
                raise ValueError("archive exceeds size limit")
            target.parent.mkdir(parents=True,exist_ok=True)
            with t.extractfile(m) as src,target.open("xb") as dst:
                while data:=src.read(1024*1024):
                    dst.write(data)
            target.chmod(0o755 if m.mode&0o111 else 0o644)

def release_asset(metadata,expected=None):
    if metadata.get("draft") or metadata.get("prerelease"):
        raise ValueError("stable release required")
    tag=metadata.get("tag_name","")
    if not VERSION_RE.fullmatch(tag):
        raise ValueError("versioned stable release required")
    name=f"masi-english-{tag}.tar.gz"
    url=f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    matches=[a for a in metadata.get("assets",[]) if a.get("name")==name and a.get("browser_download_url")==url]
    if len(matches)!=1:
        raise ValueError("release bundle not found")
    d=matches[0].get("digest","") or ""
    if d.startswith("sha256:"):
        d=d[7:]
    else:
        d=""
    if expected and d and not hmac.compare_digest(expected.lower(),d.lower()):
        raise ValueError("release digest differs from pinned digest")
    checksum=expected or d
    if not re.fullmatch(r"[a-fA-F0-9]{64}",checksum):
        raise ValueError("release has no trusted SHA-256; supply --sha256")
    return tag,url,checksum.lower()
