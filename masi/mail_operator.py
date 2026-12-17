"""Root-operated through ms; never emit credentials or perform a test send."""
import os
import sys
import json
os.environ.setdefault("DJANGO_SETTINGS_MODULE","masi.settings")
import django
django.setup()
from django.conf import settings
from . import mail_queue
from .chat_mailer import status
from .lifecycle import LifecycleSchedule

if __name__=="__main__":
    if len(sys.argv)!=2 or sys.argv[1] not in ("validate","status"):
        raise SystemExit("Invalid mail operation.")
    if sys.argv[1]=="validate":
        if not settings.SMTP_CONFIGURED:
            raise SystemExit("Incomplete or invalid SMTP settings; mail remains disabled.")
    else:
        print(json.dumps({**mail_queue.status(),"chat":status(LifecycleSchedule(settings.SCHEDULE_DB))},ensure_ascii=False))
