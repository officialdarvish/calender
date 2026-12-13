"""Opt-in real sandbox API exercise. A human must approve with a sandbox buyer.
Never load production data. Secrets are inherited from protected local configuration.
"""
import argparse
from datetime import datetime,time,timedelta
from pathlib import Path
import tempfile
import json
import sys
import re
import os
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from masi import orders,paypal_sandbox as p
from masi.lifecycle import LifecycleSchedule
from masi.scheduling import TEHRAN

def fixture(s):
    day=datetime.now(TEHRAN).date()+timedelta(days=1)
    start=datetime.combine(day,time(10),TEHRAN)
    s.set_window(start,start+timedelta(hours=2),True)
    s.set_prices({"25":{"amount":"1","currency":"EUR"},"50":{"amount":"2","currency":"EUR"}})
    items=[{"start":(start+timedelta(minutes=30*i)).isoformat(),"duration":25,"price_revision":1} for i in range(4)]
    return orders.create(s,"sandbox-fixture","four-fixture",items,"Asia/Tehran","en",ttl=1800,payable=p.supports_amount)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--return-host",required=True,help="Dedicated disposable HTTPS test host, not production")
    parser.add_argument("--run-sandbox",action="store_true")
    args=parser.parse_args()
    if not args.run_sandbox or not p.configured():
        print(json.dumps({"paypal_sandbox":"SKIP","reason":"explicit opt-in and sandbox configuration required"}))
        return 2
    host=args.return_host.lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]+\.[a-z]{2,63}",host) or host.endswith("masienglish.ir") or host==os.environ.get("MASI_PUBLIC_HOST"):
        parser.error("Use a separate non-production test hostname")
    if p.BASE!="https://api-m.sandbox.paypal.com":
        raise RuntimeError("Sandbox endpoint required")
    with tempfile.TemporaryDirectory(prefix="masi-paypal-sandbox-") as tmp:
        s=LifecycleSchedule(Path(tmp)/"fixture.sqlite3")
        local=fixture(s)
        assert not s.mine("sandbox-fixture")
        link=p.create(s,"sandbox-fixture",local["id"],host)
        print("Open ONLY with a PayPal Sandbox buyer account:",link["approval_url"],flush=True)
        if input("After sandbox approval, type CAPTURE SANDBOX: ")!="CAPTURE SANDBOX":
            print(json.dumps({"paypal_sandbox":"SKIP","reason":"buyer approval not confirmed"}))
            return 2
        paid=p.capture(s,"sandbox-fixture",local["id"])
        if paid["state"]!="confirmed" or paid["payment_state"]!="paid":
            print(json.dumps({"paypal_sandbox":"FAIL","state":paid["state"],"payment":paid["payment_state"]}))
            return 1
        again=p.capture(s,"sandbox-fixture",local["id"])
        before=[x["id"] for x in paid["lessons"] if "id" in x]
        ids=[x["booking_id"] for x in paid["lessons"]]
        assert len(set(ids))==4 and all(ids)
        assert ids==[x["booking_id"] for x in again["lessons"]]
        assert len(s.mine("sandbox-fixture"))==4
        print(json.dumps({"paypal_sandbox":"PASS","lesson_count":4,"amount":"4 EUR (sandbox)","repeat_capture_same_bookings":True,"webhook":"not exercised by this manual harness"}))
        return 0
if __name__=="__main__":
    try:raise SystemExit(main())
    except (OSError,ValueError,RuntimeError,AssertionError) as exc:
        # Never dump credentials, provider response bodies or headers.
        print(json.dumps({"paypal_sandbox":"FAIL","error_type":type(exc).__name__}))
        raise SystemExit(1)
