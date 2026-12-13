"""Non-destructive helpers, not an installer or an Nginx configurator."""
import errno
import hashlib
import hmac
import re
import socket
from contextlib import contextmanager


@contextmanager
def reserve_loopback_port(preferred=None, first=18080, last=18180):
    """Hold an IPv4 loopback listener until the context exits.

    A future launcher must inherit this socket or retry on bind failure;
    closing it before launch creates a race. No public interfaces are bound.
    """
    if not 1024 <= first <= last <= 65535:
        raise ValueError('invalid port range')
    candidates=list(range(first,last+1))
    if preferred in candidates:
        candidates.remove(preferred)
        candidates.insert(0,preferred)
    for port in candidates:
        listener=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:
            listener.bind(('127.0.0.1',port))
            listener.listen(16)
        except OSError as exc:
            listener.close()
            if exc.errno==errno.EADDRINUSE:
                continue
            raise
        try:
            yield listener
        finally:
            listener.close()
        return
    raise RuntimeError('No available loopback port in configured range')


def verify_sha256(path, expected):
    """Check a pinned, independently trusted digest before using a file."""
    if not isinstance(expected,str) or not re.fullmatch(r'[0-9a-fA-F]{64}',expected):
        raise ValueError('a complete SHA-256 digest is required')
    with open(path,'rb') as f:
        actual=hashlib.file_digest(f,'sha256').hexdigest()
    if not hmac.compare_digest(actual,expected.lower()):
        raise ValueError('SHA-256 mismatch')
    return actual
