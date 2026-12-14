import io
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from masi.deployment import *

class DeploymentTests(unittest.TestCase):
    def test_domain_and_dns(self):
        self.assertEqual(domains("MASIENGLISH.IR","panel.masienglish.ir"),("masienglish.ir","panel.masienglish.ir"))
        for bad in ["a;server","a\n.example.org","*.example.org","127.0.0.1","example.org/path"]:
            with self.assertRaises(ValueError):
                hostname(bad)
        self.assertEqual(verify_dns(["192.0.2.1"],["192.0.2.1"]),["192.0.2.1"])
        with self.assertRaises(ValueError):
            verify_dns(["192.0.2.1","192.0.2.2"],["192.0.2.1"])
    def test_shared_nginx_ownership(self):
        rows='LISTEN 0 511 0.0.0.0:80 0.0.0.0:* users:(("nginx",pid=1,fd=1))\nLISTEN 0 5 0.0.0.0:443 0.0.0.0:* users:(("apache2",pid=2,fd=2))'
        self.assertEqual(len(conflicting_listeners(rows)),1)
        dump="# configuration file /etc/nginx/conf.d/other.conf:\nserver { server_name *.example.org; }\n# configuration file /etc/nginx/conf.d/masi-english.conf:\nserver { server_name unrelated.test; }"
        self.assertEqual(nginx_conflicts(dump,["panel.example.org"]),[("/etc/nginx/conf.d/other.conf","*.example.org")])
        self.assertEqual(nginx_conflicts(dump,["unrelated.test"]),[])
    def test_configs(self):
        a,b="masienglish.ir","panel.masienglish.ir"
        c=cert_name(a,b)
        conf=nginx_config(a,b,18081,c,ipv6=True)
        self.assertIn("proxy_pass http://127.0.0.1:18081;",conf)
        self.assertIn("location ^~ /.well-known/acme-challenge/",conf)
        self.assertEqual(conf.count("server_name "+a+";"),2)
        self.assertIn("ListenStream=127.0.0.1:18081",units(18081)["masi-english.socket"])
        self.assertIn("--bind 127.0.0.1:18081",units(18081)["masi-english.service"])
        self.assertIn("Sockets=masi-english.socket",units(18081)["masi-english.service"])
        self.assertNotIn("fd://",units(18081)["masi-english.service"])
        self.assertIn("location / { return 503; }",nginx_config(a,b,18081,c,maintenance=True))
        self.assertIn("location = /healthz",nginx_config(a,b,18081,c,maintenance=True))
        self.assertIn("new.example.org",nginx_config(a,b,18081,c,challenge_only=["new.example.org"]))
        with self.assertRaises(ValueError):
            nginx_config(a,b,80,c)
    def test_archive_and_hash(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            archive=root/"ok.tar.gz"
            with tarfile.open(archive,"w:gz") as t:
                info=tarfile.TarInfo("bundle/VERSION");info.size=5
                t.addfile(info,io.BytesIO(b"0.1.0"))
            out=root/"out";out.mkdir()
            verify_digest(archive,digest(archive))
            extract_checked(archive,out,strip_root=True)
            self.assertEqual((out/"VERSION").read_text(),"0.1.0")
            for name in ["../escape","/absolute","bundle/../../escape"]:
                bad=root/"bad.tar.gz"
                with tarfile.open(bad,"w:gz") as t:
                    i=tarfile.TarInfo(name);i.size=1;t.addfile(i,io.BytesIO(b"x"))
                dest=root/"bad";dest.mkdir()
                with self.assertRaises(ValueError):
                    extract_checked(bad,dest)
                dest.rmdir()
    def test_release_asset(self):
        tag="v1.0.0";name="masi-english-"+tag+".tar.gz"
        d={"tag_name":tag,"assets":[{"name":name,"browser_download_url":f"https://github.com/{REPO}/releases/download/{tag}/{name}","digest":"sha256:"+"a"*64}]}
        self.assertEqual(release_asset(d)[2],"a"*64)
        with self.assertRaises(ValueError):
            release_asset({**d,"prerelease":True})
        with self.assertRaises(ValueError):
            release_asset(d,"b"*64)
