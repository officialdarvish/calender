"""Online SQLite-only backup. Not a complete or encrypted VPS backup."""
import hashlib
import os
import sqlite3
from pathlib import Path


def snapshot(source, destination):
    source, destination = Path(source).resolve(strict=True), Path(destination).absolute()
    if not source.is_file() or source == destination.resolve():
        raise ValueError('distinct database source and destination required')
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        src = sqlite3.connect(source.as_uri()+'?mode=ro', uri=True, timeout=15)
        try:
            dst = sqlite3.connect(destination)
            try:
                src.backup(dst, pages=128, sleep=.05)
                if dst.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                    raise RuntimeError('backup integrity check failed')
            finally:
                dst.close()
        finally:
            src.close()
        with destination.open('rb') as f:
            digest=hashlib.file_digest(f,'sha256').hexdigest()
            os.fsync(f.fileno())
        return {'path':str(destination),'bytes':destination.stat().st_size,'sha256':digest}
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
