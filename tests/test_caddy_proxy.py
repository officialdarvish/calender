import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from masi import deployment as d,caddy_proxy as c,ops

class ProxyTests(unittest.TestCase):
    def test_detect(self):
        def row(owner,port):
            return f'LISTEN 0 4096 *:{port} *:* users:(("{owner}",pid=9,fd=3))'
        self.assertEqual(d.public_proxy(row("caddy",80)+"\n"+row("caddy",443)),"caddy")
        self.assertEqual(d.public_proxy(row("nginx",443)),"nginx")
        self.assertIsNone(d.public_proxy(row("other",18080)))
        for rows in (row("apache2",80),row("nginx",80)+"\n"+row("caddy",443),"LISTEN 0 4096 *:443 *:*"):
            with self.assertRaises(RuntimeError): d.public_proxy(rows)
    def test_explicit_consent(self):
        import io
        class Terminal(io.StringIO):
            def write(self,text):return len(text)
        for answer,expected in (("caddy\n","caddy"),("\n",None),("nginx\n",None)):
            with patch("builtins.open",side_effect=[Terminal(answer),Terminal()]):
                if expected:self.assertEqual(ops.choose_proxy("caddy"),expected)
                else:
                    with self.assertRaises(RuntimeError):ops.choose_proxy("caddy")
    def test_render(self):
        state={"public":"one.example.test","panel":"two.example.test","port":18081,"email":"test@example.test","redirects":[("old.example.test","one.example.test","unused")]}
        conf=c.render(state)
        self.assertIn("reverse_proxy 127.0.0.1:18081",conf)
        self.assertIn("tls test@example.test",conf)
        self.assertIn("redir https://one.example.test{uri} 301",conf)
        self.assertIn("respond",c.render(state,maintenance=True,retired=["old.example.test"],challenge=["new.example.test"]))
        with self.assertRaises(ValueError):c.render({**state,"email":"a@example.test\nimport bad"})
    def test_conflicts(self):
        def config(host):
            return {"apps":{"http":{"servers":{"s":{"listen":[":443"],"routes":[{"match":[{"host":[host]}]}]}}}}}
        c.conflicts(config("unrelated.example.test"),["site.example.test"])
        for host in ("*.example.test","site.example.test"):
            with self.assertRaises(RuntimeError):c.conflicts(config(host),["site.example.test"])
    def test_fragment_apply_rollback_and_uninstall(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"Caddyfile"; root.write_bytes(b"# unrelated\r\nother.example.test { respond ok }\r\n")
            fragment=Path(tmp)/"masi.caddyfile"
            original=root.read_bytes()
            fake=Mock()
            def write_root(value,st):root.write_bytes(value.encode())
            with patch.object(c,"ROOT",root),patch.object(c,"FRAGMENT",fragment),patch.object(c,"service_check",side_effect=lambda o:root.read_bytes().decode()),patch.object(c,"regular",return_value=root.stat()),patch.object(c,"root_write",side_effect=write_root),patch.object(c,"verify_synced",return_value={}),patch.object(c,"live",return_value={}):
                content=d.MARKER+"\nsite.example.test { respond ok }\n"
                fake.run.side_effect=[RuntimeError("invalid candidate"),Mock()]
                with self.assertRaises(RuntimeError):c.apply(fake,content)
                self.assertEqual(root.read_bytes(),original)
                self.assertFalse(fragment.exists())
                fake.ctl.assert_not_called()
                fake.run.side_effect=None
                c.apply(fake,content)
                self.assertEqual(root.read_bytes(),original+c.IMPORT.encode())
                self.assertEqual(fragment.read_text(),content)
                c.apply(fake,content+"# updated\n")
                self.assertEqual(root.read_bytes(),original+c.IMPORT.encode())
                c.apply(fake,None)
                self.assertEqual(root.read_bytes(),original)
                self.assertFalse(fragment.exists())
