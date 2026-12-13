"""Isolated real TCP/Nginx/GPG/SQLite checks. Not a complete VPS installation."""
import contextlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from masi import deployment as d
from masi.backup import snapshot

report={"scope":"isolated runner: real local Nginx, TCP, self-signed TLS and GPG; not VPS installation or public ACME", "checks":{}}
def run(*args,**kwargs):
    return subprocess.run(list(map(str,args)),check=True,capture_output=True,text=True,**kwargs)
def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path!="/healthz":
            self.send_error(404)
            return
        body=json.dumps({"status":"ok","host":self.headers.get("Host")}).encode()
        self.send_response(200);self.end_headers();self.wfile.write(body)
    def log_message(self,*a):pass

def main():
    with tempfile.TemporaryDirectory(prefix="masi-lab-") as directory:
        root=Path(directory)
        public,panel="masi.example.test","panel.masi.example.test"
        cert=d.cert_name(public,panel)
        certdir=root/"cert";certdir.mkdir()
        run("openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN="+public,
            "-addext","subjectAltName=DNS:"+public+",DNS:"+panel,
            "-keyout",certdir/"privkey.pem","-out",certdir/"fullchain.pem")
        acme=root/"acme";(acme/".well-known/acme-challenge").mkdir(parents=True)
        (acme/".well-known/acme-challenge/check").write_text("fixture")
        httpport,tlsport=free_port(),free_port()
        if httpport==tlsport:tlsport=free_port()
        # Real occupied internal TCP port, never stop the other listener.
        with socket.socket() as busy:
            busy.bind(("127.0.0.1",0));busy.listen()
            with socket.socket() as probe:
                try:probe.bind(busy.getsockname())
                except OSError:report["checks"]["occupied_port_refused"]=True
                else:raise AssertionError("occupied port accepted")
        # Use a real local backend on the project's allowed port range.
        server=None
        for port in range(18080,18181):
            try:server=ThreadingHTTPServer(("127.0.0.1",port),Health);break
            except OSError:continue
        if server is None:raise RuntimeError("no test backend port")
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        conf=root/"nginx.conf"
        def config(maintenance=False):
            body=d.nginx_config(public,panel,port,cert,maintenance=maintenance)
            body=body.replace("listen 80;","listen 127.0.0.1:"+str(httpport)+";").replace("listen 443 ssl;","listen 127.0.0.1:"+str(tlsport)+" ssl;").replace(d.cert_path(cert),str(certdir)).replace("/var/lib/masi-english/acme",str(acme))
            # Existing unrelated virtual host is kept in the same real Nginx instance.
            body+="\nserver { listen 127.0.0.1:"+str(httpport)+"; server_name other.example.test; return 200 'unrelated'; }\n"
            return "pid "+str(root/"nginx.pid")+"; error_log "+str(root/"error.log")+"; events {} http { access_log off; client_body_temp_path "+str(root/"body")+"; proxy_temp_path "+str(root/"proxy")+"; fastcgi_temp_path "+str(root/"fastcgi")+"; uwsgi_temp_path "+str(root/"uwsgi")+"; scgi_temp_path "+str(root/"scgi")+";\n"+body+"}\n"
        conf.write_text(config())
        args=["nginx","-p",str(root)+"/","-c",str(conf)]
        run(*args,"-t")
        report["checks"]["nginx_syntax"]=True
        proc=subprocess.Popen([*args,"-g","daemon off;"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            def curl(host,p,scheme,path,trust=False):
                cmd=["curl","--noproxy","*","-fsS","--max-time","3","--resolve",f"{host}:{p}:127.0.0.1"]
                if trust:cmd+=["--cacert",str(certdir/"fullchain.pem")]
                return run(*cmd,f"{scheme}://{host}:{p}{path}").stdout
            for _ in range(30):
                try:
                    if curl("other.example.test",httpport,"http","/")=="unrelated":break
                except subprocess.CalledProcessError:time.sleep(.1)
            else:raise RuntimeError("nginx did not start")
            for host in (public,panel):
                assert json.loads(curl(host,tlsport,"https","/healthz",True))["host"]==host
                assert curl(host,httpport,"http","/.well-known/acme-challenge/check")=="fixture"
            report["checks"]["both_hosts_local_tls_health"]=True
            report["checks"]["http01_webroot"]=True
            try:curl(public,tlsport,"https","/healthz")
            except subprocess.CalledProcessError:report["checks"]["untrusted_tls_rejected"]=True
            else:raise AssertionError("untrusted cert accepted")
            conf.write_text(config(maintenance=True))
            run(*args,"-t");run(*args,"-s","reload")
            for _ in range(30):
                try:curl(public,tlsport,"https","/",True)
                except subprocess.CalledProcessError:break
                time.sleep(.1)
            assert curl("other.example.test",httpport,"http","/")=="unrelated"
            assert json.loads(curl(panel,tlsport,"https","/healthz",True))["status"]=="ok"
            report["checks"]["unrelated_host_preserved"]=True
        finally:
            proc.terminate();proc.wait(timeout=10)
            server.shutdown();server.server_close()
        # Real encrypted archive, independent SQLite restoration and checksum.
        original=root/"original.sqlite3"
        with sqlite3.connect(original) as db:
            db.execute("CREATE TABLE sample(value TEXT)")
            db.execute("INSERT INTO sample VALUES ('fixture')")
        stage=root/"snapshot";stage.mkdir()
        snapshot(original,stage/"db.sqlite3")
        archive=root/"backup.tar.gz"
        with tarfile.open(archive,"w:gz") as t:t.add(stage,arcname="snapshot")
        encrypted=root/"backup.gpg";plain=root/"decrypted.tar.gz"
        gpg_home=root/"gpg";gpg_home.mkdir(mode=0o700)
        gpg=["gpg","--homedir",str(gpg_home),"--batch","--pinentry-mode","loopback","--passphrase-fd","0"]
        run(*gpg,"--symmetric","--cipher-algo","AES256","--output",encrypted,archive,input="fixture-only-secret\n")
        run(*gpg,"--decrypt","--output",plain,encrypted,input="fixture-only-secret\n")
        assert d.digest(plain)==d.digest(archive)
        dest=root/"separate-restore";dest.mkdir()
        d.extract_checked(plain,dest,strip_root=True)
        with sqlite3.connect(dest/"db.sqlite3") as db:
            assert db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
            assert db.execute("SELECT value FROM sample").fetchone()==("fixture",)
        report["checks"]["real_gpg_and_separate_sqlite_restore"]=True
        report["checks"]["encrypted_fixture_sha256"]=d.digest(encrypted)
        report["checks"]["release_gate"]="development candidate remains non-installable"
if __name__=="__main__":
    try:main()
    finally:
        Path("deployment-lab-report.json").write_text(json.dumps(report,indent=2)+"\n")
        print(json.dumps(report,indent=2))
