"""Root-controlled installation of the separate read-only crypto timer."""
import json
from . import deployment as d

SERVICE="masi-english-crypto.service"
TIMER="masi-english-crypto.timer"

def install(o):
    units={SERVICE:d.MARKER+"""
[Unit]
Description=Masi English dedicated BSC scanner
After=network-online.target
[Service]
Type=oneshot
User=masi-english
Group=masi-english
WorkingDirectory=/opt/masi-english/current
EnvironmentFile=/etc/masi-english/env
ExecStart=/opt/masi-english/current/.venv/bin/python -m masi.crypto_scan_tick
TimeoutStartSec=90
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/masi-english
UMask=0077
""",TIMER:d.MARKER+"""
[Unit]
Description=Masi English read-only BSC polling
[Timer]
OnBootSec=5s
OnUnitInactiveSec=5s
AccuracySec=1s
Unit=masi-english-crypto.service
[Install]
WantedBy=timers.target
"""}
    for name,value in units.items():
        o.assert_managed(d.UNIT/name)
        d.atomic_write(d.UNIT/name,value,0o644)
    o.ctl("daemon-reload")
    o.ctl("enable",TIMER)
    o.ctl("start",TIMER)

def main():
    import os
    import django
    os.environ.setdefault("DJANGO_SETTINGS_MODULE","masi.settings")
    django.setup()
    from django.conf import settings
    from .lifecycle import LifecycleSchedule
    from .bsc_pool import owner_status
    state=owner_status(LifecycleSchedule(settings.SCHEDULE_DB))
    print(json.dumps({k:state[k] for k in ("enabled","rpc_configured","healthy","health","free","used")},ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
