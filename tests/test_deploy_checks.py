import hashlib
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from masi import ops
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
    def test_installer_os_allowlist(self):
        for distro, version, allowed in (
            ("ubuntu", "24.04", True), ("ubuntu", "26.04", True),
            ("debian", "12", True), ("debian", "13", True),
            ("ubuntu", "22.04", False), ("ubuntu", "26.10", False),
            ("debian", "11", False), ("other", "26.04", False),
        ):
            with self.subTest(distro=distro, version=version):
                with patch.object(Path, "read_text", return_value=f'ID={distro}\nVERSION_ID="{version}"\n'), \
                     patch.object(Path, "is_dir", return_value=True):
                    if allowed:
                        ops.os_check()
                    else:
                        with self.assertRaisesRegex(RuntimeError, r"unsupported OS: .*supported OS"):
                            ops.os_check()

    def test_installer_ubuntu_26_still_requires_systemd(self):
        with patch.object(Path, "read_text", return_value='ID=ubuntu\nVERSION_ID="26.04"\n'), \
             patch.object(Path, "is_dir", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "systemd must be active"):
                ops.os_check()

    def test_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'artifact';p.write_bytes(b'candidate')
            expected=hashlib.sha256(b'candidate').hexdigest()
            self.assertEqual(verify_sha256(p,expected),expected)
            with self.assertRaises(ValueError): verify_sha256(p,'0'*64)
            with self.assertRaises(ValueError): verify_sha256(p,'123')

if __name__=='__main__': unittest.main()
