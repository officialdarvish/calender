"""Owner-managed encrypted support bot credentials, separate from other bots."""
import base64
import hmac
import json
import os
import re
import stat

from Crypto.Cipher import AES
from django.conf import settings
from .deployment import atomic_write

AAD=b'masi:support-bot:v1'


def path():
    return settings.DATA_DIR/'support-telegram.gcm'


def key():
    return hmac.digest(settings.SECRET_KEY.encode(),AAD,'sha256')


def clean(token,chat):
    token=token.strip()
    chat=chat.strip()
    if not re.fullmatch(r'[0-9]{5,20}:[A-Za-z0-9_-]{20,128}',token) or not re.fullmatch(r'[1-9][0-9]{0,15}',chat):
        raise ValueError('invalid_support_telegram')
    other_ids={os.environ.get(name,'').strip().split(':')[0] for name in
               ('MASI_TELEGRAM_TOKEN','MASI_BACKUP_TELEGRAM_TOKEN')}
    if token.split(':')[0] in other_ids:
        raise ValueError('support_requires_dedicated_bot')
    return {'token':token,'chat':chat,'enabled':True}


def read():
    try:
        fd=os.open(path(),os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        token=os.environ.get('MASI_SUPPORT_TELEGRAM_BOT_TOKEN','')
        chat=os.environ.get('MASI_SUPPORT_TELEGRAM_CHAT_ID','')
        return clean(token,chat) if token or chat else None
    with os.fdopen(fd,'rb') as f:
        mode=os.fstat(f.fileno()).st_mode
        if not stat.S_ISREG(mode) or stat.S_IMODE(mode)!=0o600:
            raise ValueError('invalid_support_profile')
        raw=f.read(4097)
    if len(raw)>4096:
        raise ValueError('invalid_support_profile')
    blob=base64.b64decode(raw,validate=True)
    cipher=AES.new(key(),AES.MODE_GCM,nonce=blob[:16])
    cipher.update(AAD)
    data=json.loads(cipher.decrypt_and_verify(blob[32:],blob[16:32]))
    return {**clean(data['token'],data['chat']),'enabled': data.get('enabled',True) is True}


def write(token,chat,enabled=True):
    data={**clean(token,chat),'enabled':enabled is True}
    cipher=AES.new(key(),AES.MODE_GCM)
    cipher.update(AAD)
    raw,tag=cipher.encrypt_and_digest(json.dumps(data).encode())
    atomic_write(path(),base64.b64encode(cipher.nonce+tag+raw),0o600)
