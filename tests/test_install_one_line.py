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
                for name in ["masi-english-v1.2.3/masi/" + m for m in (*bootstrap["MODULES"], bootstrap["PROXY_MODULE"])] + ["../../unexpected"]:
                    data = b"pass"
                    member = tarfile.TarInfo(name)
                    member.size = len(data)
                    writer.addfile(member, io.BytesIO(data))
            extract(archive, root, "v1.2.3")
            self.assertEqual({p.name for p in (root / "masi").iterdir()}, set((*bootstrap["MODULES"], bootstrap["PROXY_MODULE"])))
            self.assertFalse((root / "unexpected").exists())

    def test_actual_installer_import_from_extracted_release(self):
        import subprocess
        import sys
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "asset.tar.gz"
            with tarfile.open(archive, "w:gz") as writer:
                for name in (*bootstrap["MODULES"], bootstrap["PROXY_MODULE"]):
                    writer.add(source / "masi" / name, arcname="masi-english-v0.1.2/masi/" + name)
            dest = root / "extract"
            dest.mkdir()
            extract(archive, dest, "v0.1.2")
            entry = "import sys; sys.path.insert(0,sys.argv.pop(1)); from masi.ops import main; raise SystemExit(main())"
            result = subprocess.run([sys.executable, "-I", "-c", entry, str(dest), "install", "--help"], cwd=dest, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--archive", result.stdout)

    def test_missing_proxy_dependency_fails_before_invocation_and_old_tag_works(self):
        for tag in ("v0.1.1", "v0.1.2"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                archive = root / "asset.tar.gz"
                with tarfile.open(archive, "w:gz") as writer:
                    for name in bootstrap["MODULES"]:
                        member = tarfile.TarInfo(f"masi-english-{tag}/masi/{name}")
                        member.size = 4
                        writer.addfile(member, io.BytesIO(b"pass"))
                if tag == "v0.1.2":
                    with self.assertRaisesRegex(ValueError, "missing required installer modules"):
                        extract(archive, root, tag)
                else:
                    extract(archive, root, tag)
                    self.assertEqual({p.name for p in (root / "masi").iterdir()}, set(bootstrap["MODULES"]))
