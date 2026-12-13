import hashlib
import socket
import tempfile
import unittest
from pathlib import Path
from masi.deploy_checks import reserve_loopback_port, verify_sha256

class TestDeployChecks(unittest.TestCase):
    def test_skip_occupied_and_keep_preferred(self):
        with reserve_loopback_port() as first:
            port=first.getsockname()[1]
            with reserve_loopback_port(preferred=port) as second:
                self.assertNotEqual(second.getsockname()[1],port)
                self.assertEqual(second.getsockname()[0],'127.0.0.1')
            with self.assertRaises(RuntimeError):
                with reserve_loopback_port(first=port,last=port): pass
        with reserve_loopback_port(preferred=port) as again:
            self.assertEqual(again.getsockname()[1],port)
    def test_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'artifact';p.write_bytes(b'candidate')
            expected=hashlib.sha256(b'candidate').hexdigest()
            self.assertEqual(verify_sha256(p,expected),expected)
            with self.assertRaises(ValueError): verify_sha256(p,'0'*64)
            with self.assertRaises(ValueError): verify_sha256(p,'123')

if __name__=='__main__': unittest.main()
