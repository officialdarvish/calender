"""Owner-managed Gmail submission override. Other providers remain VPS-configured."""
import base64
import binascii
import hmac
import json
import os
import re
import stat
from Crypto.Cipher import AES
from django.conf import settings
from django.core.validators import validate_email
from .deployment import atomic_write

FILE = "smtp-panel.gcm"
HOST = "smtp.gmail.com"
PORT = 587
AAD = b"masi:panel-smtp:gmail:v1"


def path():
    return settings.DATA_DIR / FILE


def key():
    return hmac.digest(settings.SECRET_KEY.encode(), AAD, 'sha256')


def clean(email, password, notifications):
    email = str(email).strip()
    password = re.sub(r'[ \t]', '', str(password))
    validate_email(email)
    if len(email) > 254 or not re.fullmatch(r'[A-Za-z0-9]{16}', password):
        raise ValueError('invalid Gmail app password')
    return {'email': email, 'password': password, 'notifications': bool(notifications)}


def read():
    """Return no override for an absent file, but fail closed on a broken one."""
    try:
        fd = os.open(path(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        mode = os.fstat(stream.fileno()).st_mode
        if not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o600:
            raise ValueError('invalid profile storage')
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError('invalid profile size')
    try:
        sealed = base64.b64decode(raw, validate=True)
        if len(sealed) < 33:
            raise ValueError('invalid profile data')
        cipher = AES.new(key(), AES.MODE_GCM, nonce=sealed[:16])
        cipher.update(AAD)
        data = json.loads(cipher.decrypt_and_verify(sealed[32:], sealed[16:32]))
        if not isinstance(data['notifications'], bool):
            raise ValueError('invalid profile options')
        return clean(data['email'], data['password'], data['notifications'])
    except (binascii.Error, KeyError, TypeError) as exc:
        raise ValueError('invalid profile data') from exc


def write(profile):
    cipher = AES.new(key(), AES.MODE_GCM)
    cipher.update(AAD)
    payload = json.dumps(profile, separators=(',', ':')).encode()
    encrypted, tag = cipher.encrypt_and_digest(payload)
    atomic_write(path(), base64.b64encode(cipher.nonce + tag + encrypted), 0o600)


def reset():
    path().unlink(missing_ok=True)
