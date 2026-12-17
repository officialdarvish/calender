"""File-backed auth DB for browser LiveServerTestCase, never production settings."""
from copy import deepcopy
from .settings import *

# Django otherwise shares a single SQLite in-memory connection with the
# live-server threads. Concurrent browser requests (slots, bookings, prices,
# auth) then race on the same connection. Production uses a file-backed DB.
DATABASES = deepcopy(DATABASES)
DATABASES["default"]["TEST"] = {"NAME": DATA_DIR / "browser-test-auth.sqlite3"}
