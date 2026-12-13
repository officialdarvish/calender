import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import runpy

bootstrap = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/install-one-line.py"))
select = bootstrap["select_release"]
extract = bootstrap["extract_installer"]
download = bootstrap["download"]


class BootstrapTests(unittest.TestCase):
    def info(self):
        return {"tag_name": "v1.2.3", "assets": [{
            "name": "masi-english-v1.2.3.tar.gz",
            "browser_download_url": "https://github.com/officialdarvish/calender/releases/download/v1.2.3/masi-english-v1.2.3.tar.gz",
            "digest": "sha256:" + "a" * 64,
        }]}

    def test_stable_release_and_pinned_digest(self):
        self.assertEqual(select(self.info(), "v1.2.3", None)[2], "a" * 64)
        with self.assertRaises(ValueError):
            select(self.info(), "v1.2.3", "b" * 64)
        with self.assertRaises(ValueError):
            select({**self.info(), "prerelease": True}, None, None)
        with self.assertRaises(ValueError):
            select(self.info(), "v1.2.4", None)

    def test_wrong_asset_and_missing_digest_refused(self):
        info = self.info()
        info["assets"][0]["digest"] = ""
        with self.assertRaises(ValueError):
            select(info, None, None)
        info["assets"][0]["browser_download_url"] = "https://example.com/untrusted.tar.gz"
        with self.assertRaises(ValueError):
            select(info, None, "a" * 64)

    def test_download_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = b"sample release"
            with patch.dict(download.__globals__, {"open_https": lambda url: io.BytesIO(data)}):
                download("https://test.invalid", root / "ok", hashlib.sha256(data).hexdigest())
                with self.assertRaises(ValueError):
                    download("https://test.invalid", root / "bad", "a" * 64)

    def test_extract_only_known_regular_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "asset.tar.gz"
            with tarfile.open(archive, "w:gz") as writer:
                for name in ["masi-english-v1.2.3/masi/" + m for m in bootstrap["MODULES"]] + ["../../unexpected"]:
                    data = b"pass"
                    member = tarfile.TarInfo(name)
                    member.size = len(data)
                    writer.addfile(member, io.BytesIO(data))
            extract(archive, root, "v1.2.3")
            self.assertEqual({p.name for p in (root / "masi").iterdir()}, set(bootstrap["MODULES"]))
            self.assertFalse((root / "unexpected").exists())
