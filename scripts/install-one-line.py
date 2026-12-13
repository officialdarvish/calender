#!/usr/bin/env python3
"""Obtain a checksum-verified stable Masi English release before running its installer."""
import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlparse
from urllib.request import Request, urlopen

REPO = "officialdarvish/calender"
API = f"https://api.github.com/repos/{REPO}/releases"
VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
MODULES = ("ops.py", "deployment.py", "backup.py")
PROXY_MODULE = "caddy_proxy.py"
MAX_BYTES = 64 * 1024 * 1024


def open_https(url):
    response = urlopen(Request(url, headers={"User-Agent": "Masi-English-Installer/1"}), timeout=30)
    destination = urlparse(response.geturl())
    if destination.scheme != "https" or destination.hostname not in {
        "api.github.com", "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"
    }:
        response.close()
        raise ValueError("Unexpected GitHub download destination")
    return response


def select_release(info, requested, pinned):
    tag = info.get("tag_name", "")
    if not VERSION.fullmatch(tag) or info.get("draft") or info.get("prerelease"):
        raise ValueError("No stable release is available")
    if requested and tag != requested:
        raise ValueError("Release tag differs from requested version")
    name = f"masi-english-{tag}.tar.gz"
    url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    matches = [a for a in info.get("assets", []) if a.get("name") == name and a.get("browser_download_url") == url]
    if len(matches) != 1:
        raise ValueError("Stable release does not have the expected installer bundle")
    raw = matches[0].get("digest") or ""
    digest = raw.removeprefix("sha256:").lower() if raw.startswith("sha256:") else ""
    if pinned and digest and not hmac.compare_digest(pinned, digest):
        raise ValueError("Pinned SHA-256 differs from GitHub release digest")
    expected = pinned or digest
    if not DIGEST.fullmatch(expected):
        raise ValueError("Release lacks a valid SHA-256; provide --sha256 from the release")
    return tag, url, expected


def download(url, dest, expected):
    sha = hashlib.sha256()
    remaining = MAX_BYTES
    with open_https(url) as response, dest.open("xb") as target:
        while chunk := response.read(64 * 1024):
            remaining -= len(chunk)
            if remaining < 0:
                raise ValueError("Release bundle exceeds installer size limit")
            sha.update(chunk)
            target.write(chunk)
    if not hmac.compare_digest(sha.hexdigest(), expected):
        raise ValueError("Release SHA-256 verification failed")


def extract_installer(archive, directory, tag):
    if not VERSION.fullmatch(tag):
        raise ValueError("Invalid installer version")
    modules = MODULES + ((PROXY_MODULE,) if tuple(map(int, tag[1:].split("."))) >= (0, 1, 2) else ())
    prefix = f"masi-english-{tag}/masi/"
    package = directory / "masi"
    package.mkdir()
    with tarfile.open(archive, "r:gz") as reader:
        selected = {}
        for member in reader:
            if member.name not in {prefix + name for name in modules}:
                continue
            if member.name in selected or not member.isfile() or not 0 < member.size <= 1024 * 1024:
                raise ValueError("Release contains invalid or duplicate installer entries")
            with reader.extractfile(member) as f:
                selected[member.name] = f.read()
        if len(selected) != len(modules):
            raise ValueError("Release is missing required installer modules")
        for name in modules:
            (package / name).write_bytes(selected[prefix + name])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Stable version, e.g. v1.2.3; defaults to the latest stable release")
    parser.add_argument("--sha256", type=str.lower, help="Optional independently pinned release bundle SHA-256")
    parser.add_argument("--public", default="masienglish.ir")
    parser.add_argument("--panel", default="panel.masienglish.ir")
    parser.add_argument("--email", required=True, help="Contact email for the TLS certificate")
    parser.add_argument("--ip", action="append", required=True, help="Expected public IP of the VPS; repeat for IPv6")
    parser.add_argument("--check", action="store_true", help="Run the deployment preflight without installing")
    args = parser.parse_args()
    if args.tag and not VERSION.fullmatch(args.tag):
        parser.error("--tag must be a stable, versioned release")
    if args.sha256 and not DIGEST.fullmatch(args.sha256):
        parser.error("--sha256 must have 64 hexadecimal characters")
    try:
        try:
            with open_https(f"{API}/tags/{args.tag}" if args.tag else f"{API}/latest") as r:
                body = r.read(1024 * 1024 + 1)
        except OSError as e:
            if getattr(e, "code", None) == 404:
                raise ValueError("No published stable Masi English release found; nothing was installed") from None
            raise
        if len(body) > 1024 * 1024:
            raise ValueError("GitHub release metadata is too large")
        tag, url, expected = select_release(json.loads(body), args.tag, args.sha256)
        with tempfile.TemporaryDirectory(prefix="masi-bootstrap-") as private:
            directory = Path(private)
            archive = directory / "release.tar.gz"
            download(url, archive, expected)
            extract_installer(archive, directory, tag)
            # Ignore inherited Python environment and import only the modules from the verified release.
            entry = "import sys; sys.path.insert(0,sys.argv.pop(1)); from masi.ops import main; raise SystemExit(main())"
            command = [sys.executable, "-I", "-c", entry, private, "install",
                       "--archive", str(archive), "--sha256", expected,
                       "--public", args.public, "--panel", args.panel, "--email", args.email]
            for ip in args.ip:
                command.extend(("--ip", ip))
            if args.check:
                command.append("--check")
            if os.geteuid() != 0:
                command[:0] = ["sudo", "--"]
            return subprocess.call(command, cwd=private)
    except (OSError, ValueError, tarfile.TarError) as e:
        print(f"Masi English: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
