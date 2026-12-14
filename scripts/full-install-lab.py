"""Disposable native Ubuntu install/retry smoke test. Real systemd, Nginx, Gunicorn,
SQLite, HTTP ACME webroot and trusted local TLS. Only public certificate issuance
is simulated; never run on an operator host or use public DNS/ACME.
"""
import argparse
import io
import json
import os
import pwd
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from masi import ops as o,deployment as d

def main():
    if os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted" or os.geteuid()!=0 or not Path("/run/systemd/system").is_dir():
        raise RuntimeError("disposable GitHub-hosted systemd root runner required")
    if any(p.exists() or p.is_symlink() for p in (d.ROOT,d.CONF,d.DATA,d.BACKUPS,d.CLI,d.NGINX,*[d.UNIT/n for n in o.NAMES])):
        raise RuntimeError("fixture requires a fresh host without Masi")
    try:
        pwd.getpwnam(o.USER)
    except KeyError:
        pass
    else:
        raise RuntimeError("existing service account")
    source=Path(__file__).resolve().parents[1]
    public,panel="masi-full.example.test","panel.masi-full.example.test"
    hosts=Path("/etc/hosts")
    original_hosts=hosts.read_bytes()
    certdir=Path(d.cert_path(d.cert_name(public,panel)))
    other=Path("/etc/nginx/conf.d/masi-unrelated-fixture.conf")
    if certdir.exists() or other.exists():
        raise RuntimeError("fixture paths already exist")
    actual_run=o.run
    with tempfile.TemporaryDirectory(prefix="masi-full-install-") as tmp,socket.socket() as busy:
        root=Path(tmp)
        ca=root/"root.pem"
        # Test archive is exactly the checked-out tree, except that a development
        # VERSION may be normalized solely for this disposable install fixture.
        raw=root/"source.tar.gz"
        archive=root/"fixture.tar.gz"
        with raw.open("wb") as out:
            subprocess.run(["git","-c","safe.directory="+str(source),"archive","--format=tar.gz","--prefix=masi-fixture/","HEAD"],cwd=source,stdout=out,check=True)
        version=(source/"VERSION").read_text().strip().removesuffix("-dev")
        if not d.VERSION_RE.fullmatch("v"+version):
            raise RuntimeError("invalid test version")
        with tarfile.open(raw,"r:gz") as src,tarfile.open(archive,"w:gz") as dst:
            for m in src:
                if m.name=="masi-fixture/VERSION":
                    value=(version+"\n").encode();m.size=len(value);dst.addfile(m,io.BytesIO(value))
                else:
                    dst.addfile(m,src.extractfile(m) if m.isfile() else None)
        args=argparse.Namespace(public=public,panel=panel,email="fixture@example.test",ip=["127.0.0.1"],archive=archive,sha256=d.digest(archive),check=False)
        # Ensure the real installer skips an already occupied loopback port.
        busy.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        busy.bind(("127.0.0.1",18080));busy.listen()
        count=0
        def run(*cmd,**kwargs):
            nonlocal count
            if cmd[:2]==("certbot","certonly"):
                count+=1
                assert str(d.DATA/"acme") in cmd and public in cmd and panel in cmd
                # Actual issue_cert already checked both HTTP webroots with curl.
                if count==1:
                    raise RuntimeError("fixture ACME failure after real app startup")
                certdir.mkdir(parents=True)
                actual_run("openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN="+public,
                    "-addext","subjectAltName=DNS:"+public+",DNS:"+panel,
                    "-keyout",certdir/"privkey.pem","-out",certdir/"fullchain.pem",capture=True)
                shutil.copyfile(certdir/"fullchain.pem",ca)
                return subprocess.CompletedProcess(cmd,0)
            if cmd[0]=="curl" and str(cmd[-1]).startswith(("https://"+public+"/","https://"+panel+"/")):
                # Trust the lab CA for only our own health probes; never leak it
                # into pip, apt, public requests or the application environment.
                return actual_run("curl","--cacert",ca,*cmd[1:],**kwargs)
            return actual_run(*cmd,**kwargs)
        def unrelated():
            for _ in range(20):
                result=actual_run("curl","--noproxy","*","-fsS","--max-time","5","-H","Host: unrelated.example.test","http://127.0.0.1/",capture=True,check=False)
                if result.returncode==0 and result.stdout=="unrelated-fixture":
                    return
                time.sleep(0.25)
            raise AssertionError("unrelated fixture failed: "+repr(result.stdout[:100])+" "+result.stderr)
        try:
            hosts.write_bytes(original_hosts+b"\n127.0.0.1 "+public.encode()+b" "+panel.encode()+b"\n")
            o.deps("nginx")
            other.write_text('server { listen 80; server_name unrelated.example.test; location / { return 200 "unrelated-fixture"; } }\n')
            actual_run("nginx","-t");o.ctl("reload","nginx");unrelated()
            with patch.object(o,"choose_proxy",return_value="nginx"),patch.object(o,"run",side_effect=run):
                # ACME webroot is plain HTTP; the CA file is needed only after issuance.
                try:
                    o.install(args)
                except RuntimeError as e:
                    if str(e)!="fixture ACME failure after real app startup":
                        raise
                else:
                    raise AssertionError("first install should fail at injected ACME boundary")
                assert o.load_state()["phase"]=="failed" and count==1
                assert not d.NGINX.exists()
                unrelated()
                old_env=o.ENV.read_bytes()
                auth=d.DATA/"auth.sqlite3"
                with sqlite3.connect(auth) as db:
                    db.execute("CREATE TABLE fixture_preservation (value TEXT)")
                    db.execute("INSERT INTO fixture_preservation VALUES ('preserve')")
                account=pwd.getpwnam(o.USER)
                assert auth.stat().st_uid==account.pw_uid
                o.install(args)
                state=o.load_state()
                assert state["phase"]=="active" and state["version"]==version and state["proxy"]=="nginx"
                assert state["port"]!=18080 and count==2 and o.ENV.read_bytes()==old_env
                with sqlite3.connect(auth) as db:
                    assert db.execute("SELECT value FROM fixture_preservation").fetchone()==("preserve",)
                    assert db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
                assert o.active("masi-english.socket") and o.active("masi-english.service")
                o.health(state);o.health(state,tls=True);unrelated()
                # Explicit service restart and socket-triggered activation.
                o.ctl("restart","masi-english.service");o.health(state,tls=True)
                o.ctl("stop","masi-english.service")
                o.ctl("start","masi-english.socket")
                o.health(state,tls=True)
                assert o.active("masi-english.service")
                cli=actual_run(d.CLI,"status",capture=True)
                assert '"phase": "active"' in cli.stdout
                assert "socket: True service: True" in cli.stdout
                unrelated()
                print("PASS: actual installer, systemd socket activation, Gunicorn Django, occupied port, local ACME webroot and TLS on two hosts, injected failure and retry preserving DB/env, restart and unrelated Nginx host")
        finally:
            # Only on a fresh disposable runner. Leave protected app data for
            # diagnostics, and restore the host mapping and unrelated fixture.
            if o.owned():
                o.stop(strict=False)
                o.ctl("disable","masi-english.socket","masi-english-notify.timer",check=False)
            hosts.write_bytes(original_hosts)
            other.unlink(missing_ok=True)
            if d.NGINX.exists():
                o.configure_nginx(None)
            elif o.active("nginx"):
                o.ctl("reload","nginx")
if __name__=="__main__":main()
