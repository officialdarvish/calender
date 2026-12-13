"""Timer entry point; dry run is the default even when the timer exists."""
import os
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE","masi.settings")
django.setup()
from django.conf import settings
from .lifecycle import LifecycleSchedule
from .notifications import run as notify
from .chat_mailer import run as chat
s=LifecycleSchedule(settings.SCHEDULE_DB)
if os.environ.get("MASI_NOTIFICATIONS_ENABLED")=="1":
    if os.environ.get("MASI_SMTP_ENABLED")=="1" and os.environ.get("MASI_SMTP_HOST"):
        notify(s,"reminder",send=True)
        if os.environ.get("MASI_TEACHER_EMAIL"):
            chat(s,send=True)
    if os.environ.get("MASI_TELEGRAM_TOKEN") and os.environ.get("MASI_TELEGRAM_CHAT_ID"):
        notify(s,"telegram",send=True)
