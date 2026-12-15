"""Independent systemd scanner. No SMTP, no wallet signing, no incoming listener."""
import os
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE","masi.settings")
django.setup()
from django.conf import settings
from .lifecycle import LifecycleSchedule
from .bsc_monitor import tick
tick(LifecycleSchedule(settings.SCHEDULE_DB))
