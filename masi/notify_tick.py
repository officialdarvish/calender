"""Existing private systemd timer; auth and conversation outboxes run separately."""
import os
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE","masi.settings")
django.setup()
from django.conf import settings
from .lifecycle import LifecycleSchedule
from .notifications import run as notify
from .chat_mailer import run as chat
from .mail_queue import run as auth_mail
from .mail_transport import ready, notifications_ready
s=LifecycleSchedule(settings.SCHEDULE_DB)
from . import crypto, crypto_receipt_mail
if ready():
    crypto_receipt_mail.run(s)
    auth_mail()
    from .admin_mail import run as admin_mail
    admin_mail(s)
if notifications_ready():
    chat(s,send=True)
    notify(s,"reminder",send=True)
if os.environ.get("MASI_NOTIFICATIONS_ENABLED")=="1" and os.environ.get("MASI_TELEGRAM_TOKEN") and os.environ.get("MASI_TELEGRAM_CHAT_ID"):
    notify(s,"telegram",send=True)
crypto.run(s)

# Support uses a dedicated bot and cannot consume backup/notification updates.
from .support_tick import run as support_tick
try:
    support_tick()
except RuntimeError:
    print('Support Telegram delivery deferred')

if notifications_ready():
    from . import support, support_mail
    support_mail.run(support.prepare())
