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
        with tarfile.open(raw,"r:gz") as src,tarfile.open(archive,"w:gz",pax_headers=src.pax_headers) as dst:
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
                if (certdir/"fullchain.pem").is_file():
                    shutil.copyfile(certdir/"fullchain.pem",ca)
                    return subprocess.CompletedProcess(cmd,0)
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
                # Restore from an actually encrypted archive after uninstalling all
                # source data, source releases and configuration. No real secrets.
                from masi import backup as b,maintenance as maintenance
                fixture="exec(compile(open('scripts/backup-recovery-fixture.py').read(),'fixture','exec'), {'__name__':'__main__'})"
                def app_fixture(mode):
                    result=o.app_run(o.CURRENT.resolve(),"manage.py","shell","-c","import sys; sys.argv.append("+repr(mode)+"); "+fixture,values=o.read_env(),capture=True)
                    return next(line.removeprefix("FIXTURE=") for line in result.stdout.splitlines() if line.startswith("FIXTURE="))
                before=app_fixture("seed")
                offline=root/"offline";offline.mkdir(mode=0o700)
                external=offline/"env";shutil.copyfile(o.ENV,external);external.chmod(0o600)
                # Synthetic recovery keypair held only outside the Masi directories.
                keyring=offline/"keyring";keyring.mkdir(mode=0o700)
                gpg=("gpg","--no-options","--homedir",keyring,"--batch","--pinentry-mode","loopback")
                actual_run(*gpg,"--passphrase","","--quick-generate-key","Synthetic Recovery <fixture@example.test>","default","default","1d",capture=True)
                listing=actual_run(*gpg,"--with-colons","--fingerprint","--list-keys",capture=True).stdout
                fp=next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr:"))
                pub=offline/"public.asc";priv=offline/"private.asc"
                actual_run(*gpg,"--armor","--output",pub,"--export",fp,capture=True)
                actual_run(*gpg,"--armor","--passphrase","","--output",priv,"--export-secret-keys",fp,capture=True)
                pub.chmod(0o600);priv.chmod(0o600)
                from masi import backup_worker as w,backup_control as control
                # Synthetic Telegram service: actual encrypted bytes leave the
                # source install directories, are received, and are re-downloaded
                # and checked. No real Telegram account or token is used in CI.
                chunks=offline/"downloaded-chunks";chunks.mkdir(mode=0o700)
                class FakeTelegram:
                    def check_private(self):pass
                    def message(self,text):pass
                    def send(self,path,caption):
                        dest=chunks/path.name
                        assert not dest.exists(),"duplicate send"
                        shutil.copyfile(path,dest)
                        return path.name
                    def verify(self,file_id,expected_bytes,expected_hash):
                        dest=chunks/file_id
                        assert dest.stat().st_size==expected_bytes and b.digest(dest)==expected_hash
                d.atomic_write(w.key_path(),pub.read_bytes(),0o600)
                w.save(w.settings_path(),{"token":"123456:synthetic_fixture_token_only","chat":123456,"fingerprint":fp,"confirmed_at":w.now()})
                w.persist(w.journal())
                o.app_run(o.CURRENT.resolve(),"-c","import os; from masi.backup_control import submit; assert submit(os.environ['MASI_DATA_DIR'],'manual')",capture=True)
                real_split=b.split_archive
                with patch.object(w,"Telegram",return_value=FakeTelegram()),patch.object(b,"split_archive",side_effect=lambda a,p:real_split(a,p,chunk_bytes=4*1024*1024)):
                    for _ in range(20):
                        w.tick()
                        job=w.journal()["jobs"][-1]
                        if job["state"]=="remote_verified":
                            break
                    else:
                        raise AssertionError("backup delivery fixture did not complete: "+job["state"]+" "+str(job.get("error")))
                assert job["archive_structure_verified"] and not job["archive_decryption_verified"] and job["export_ready"]
                actual_sha=subprocess.check_output(["git","-c","safe.directory="+str(source),"rev-parse","HEAD"],cwd=source,text=True).strip()
                assert job["source_commit"]==actual_sha,"source commit missing from package metadata"
                assert all(p["state"]=="verified" for p in job["parts"])
                assert len(job["parts"])>=3
                report=job
                joined=offline/"restored.gpg";b.join_archive(chunks,joined)
                assert d.digest(joined)==report["sha256"]
                assert b.digest(control.REPORT_ROOT/"exports"/job["archive"])==job["sha256"]
                print("PASS: actual root backup queue, ciphertext delivery/re-download through simulated Telegram, checksum and owner export")
                verified=offline/"verified.tar.gz"
                assert o.decrypt_backup(joined,verified,"",priv)=="aead"
                verified.unlink()
                try:
                    o.decrypt_backup(joined,offline/"wrong-key.tar.gz","")
                except RuntimeError:
                    pass
                else:
                    raise AssertionError("archive accepted without recovery key")
                bad=offline/"damaged.gpg";bad.write_bytes(joined.read_bytes()[:-32])
                try:
                    o.decrypt_backup(bad,offline/"bad.tar.gz","",priv)
                except (RuntimeError,subprocess.CalledProcessError):
                    pass
                else:
                    raise AssertionError("damaged encrypted archive accepted")
                # Remove source data, release and config through the existing CLI.
                with patch("builtins.input",side_effect=["MASI ENGLISH","DELETE BACKUPS"]):
                    maintenance.uninstall(argparse.Namespace())
                assert all(not p.exists() for p in (d.DATA,d.CONF,d.ROOT,d.BACKUPS))
                o.install(args)
                assert not (d.DATA/"uploads"/"fixture.bin").exists()
                # Force a real transaction failure after replacing target data.
                marker=d.DATA/"target-only.txt";marker.write_text("target data must survive")
                original_app=o.app_run
                def fail_migrate(*args,**kw):
                    if "migrate" in args:
                        raise RuntimeError("synthetic restore migration failure")
                    return original_app(*args,**kw)
                failed_args=argparse.Namespace(archive=chunks,sha256=report["sha256"],secrets_file=external,private_key=priv)
                with patch.object(o,"app_run",side_effect=fail_migrate),patch("getpass.getpass",side_effect=["","fixture-safety-passphrase-2026","fixture-safety-passphrase-2026"]),patch("builtins.input",return_value="RESTORE MASI ENGLISH"):
                    try:
                        maintenance.restore(failed_args)
                    except RuntimeError as exc:
                        if str(exc)!="synthetic restore migration failure":raise
                    else:
                        raise AssertionError("restore failure injection did not fail")
                assert marker.read_text()=="target data must survive" and not (d.DATA/"uploads"/"fixture.bin").exists()
                assert not (d.CONF/"recovery.json").exists()
                o.health(o.load_state(),tls=True)
                print("PASS: actual restore rollback kept target data and working service")
                restore_start=time.monotonic()
                cli_env=dict(os.environ,CURL_CA_BUNDLE=str(ca))
                # Real ms restore command with both offline artifacts; its
                # pre-restore safety backup is also a real GPG archive.
                cli=actual_run(d.CLI,"restore",chunks,"--sha256",report["sha256"],"--secrets-file",external,"--private-key",priv,
                    env=cli_env,input="\nRESTORE MASI ENGLISH\nfixture-safety-passphrase-2026\nfixture-safety-passphrase-2026\n",capture=True,check=False)
                if cli.returncode:
                    print(cli.stdout,cli.stderr)
                    raise RuntimeError("actual restore CLI failed")
                assert "Restore replaces live data" in cli.stdout,cli.stdout
                assert app_fixture("verify")==before
                receipt=json.loads((d.CONF/"backup-restore.json").read_text())
                assert receipt["sha256"]==report["sha256"] and receipt["captured_at"]==report["captured_at"]
                assert not marker.exists()
                values=o.read_env()
                assert all(values.get(k)=="0" for k in b.DISABLED)
                assert d.digest(joined)==report["sha256"]
                unrelated();o.health(o.load_state(),tls=True)
                print("PASS: REAL ms restore on clean reinstallation, encrypted keypair, chunks, accounts authenticate, bookings/prices/chat/profile/article/upload match, transports disabled; elapsed_seconds="+str(round(time.monotonic()-restore_start,2)))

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
