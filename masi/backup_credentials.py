"""Encrypted, expiring hand-off from the owner web form to the root timer."""
import base64
import json
import os
import re
import stat
import subprocess
import time

from .backup_control import REPORT_ROOT, queue
from .deployment import atomic_write
from .backup_telegram import validate_destination

PUBLIC_NAME = "transport-key.pub"
PRIVATE_NAME = "backup-transport-key.pem"
TTL = 1800
ROOT_UID = 0
OPTS = ["-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256"]
TAG = "masi-telegram-credential-v1"
SCHEMA = """CREATE TABLE IF NOT EXISTS credential_candidate
 (slot INTEGER PRIMARY KEY CHECK(slot=1), sealed TEXT NOT NULL, stamp INTEGER NOT NULL)"""


def openssl(args, data=b"", pass_fds=()):
    try:
        return subprocess.run(
            ["/usr/bin/openssl", *args], input=data, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, check=True, timeout=8, pass_fds=pass_fds,
            env={"PATH":"/usr/bin:/bin", "LC_ALL":"C", "OPENSSL_CONF":"/dev/null"},
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError("credential encryption unavailable") from None


def publish_key(private_path, report_root, *, rotate=False):
    if private_path.is_symlink():
        raise ValueError("invalid credential key")
    if rotate or not private_path.exists():
        private = openssl(["genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072"])
        atomic_write(private_path, private)
    public = openssl(["pkey","-in",str(private_path),"-pubout"])
    atomic_write(report_root/PUBLIC_NAME, public,0o644)


def seal(token, chat):
    stamp=int(time.time())
    validate_destination(token,chat)
    payload=json.dumps([TAG,stamp,token,chat],separators=(",",":")).encode()
    fd=os.open(REPORT_ROOT/PUBLIC_NAME,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=ROOT_UID or st.st_mode&0o022 or not 1<=st.st_size<=4096:
            raise ValueError("invalid public credential key")
        box=openssl(["pkeyutl","-encrypt","-pubin","-inkey","/proc/self/fd/"+str(fd),*OPTS],payload,(fd,))
    finally:
        os.close(fd)
    return base64.b64encode(box).decode(),stamp


def open_candidate(private_key, sealed):
    if not isinstance(sealed,str) or not re.fullmatch(r"[A-Za-z0-9+/]{512}",sealed):
        raise ValueError("invalid encrypted candidate")
    payload=openssl(["pkeyutl","-decrypt","-inkey",str(private_key),*OPTS],base64.b64decode(sealed,validate=True))
    tag,stamp,token,chat=json.loads(payload)
    if tag!=TAG or type(stamp) is not int or not 0<=int(time.time())-stamp<TTL:
        raise ValueError("expired credential candidate")
    validate_destination(token,chat)
    return token,chat


def enqueue(data_dir, sealed, stamp):
    with queue(data_dir) as db:
        db.execute(SCHEMA)
        db.execute("DELETE FROM credential_candidate WHERE stamp<=?",(stamp-TTL,))
        return bool(db.execute("INSERT OR IGNORE INTO credential_candidate VALUES(1,?,?)",(sealed,stamp)).rowcount)


def pending(data_dir):
    with queue(data_dir) as db:
        db.execute(SCHEMA)
        row=db.execute("SELECT sealed FROM credential_candidate WHERE length(sealed)=512").fetchone()
        return row[0] if row else None


def clear(data_dir, sealed):
    with queue(data_dir) as db:
        db.execute(SCHEMA)
        db.execute("DELETE FROM credential_candidate WHERE sealed=?",(sealed,))
