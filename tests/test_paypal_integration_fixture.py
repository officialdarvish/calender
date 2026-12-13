"""Real SQLite and production adapter, fake external HTTP only."""
import unittest
from unittest.mock import patch
from datetime import datetime,time,timedelta
from tempfile import TemporaryDirectory
from pathlib import Path
from masi import orders,paypal_sandbox as p
from masi.lifecycle import LifecycleSchedule
from masi.scheduling import TEHRAN

class AdapterFixture(unittest.TestCase):
    def test_create_approve_capture_webhook_four_lessons(self):
        env={"MASI_ORDER_HOLDS_ENABLED":"1","MASI_PAYPAL_SANDBOX_ENABLED":"1","MASI_PAYPAL_CLIENT_ID":"fake","MASI_PAYPAL_CLIENT_SECRET":"fake","MASI_PAYPAL_MERCHANT_ID":"MERCHANT","MASI_PAYPAL_WEBHOOK_ID":"fake"}
        with TemporaryDirectory() as tmp,patch.dict("os.environ",env):
            s=LifecycleSchedule(Path(tmp)/"db")
            start=datetime.combine(datetime.now(TEHRAN).date()+timedelta(days=1),time(10),TEHRAN)
            s.set_window(start,start+timedelta(hours=2),True)
            s.set_prices({"25":{"amount":"1","currency":"EUR"},"50":{"amount":"2","currency":"EUR"}})
            local=orders.create(s,"a","four",[{"start":(start+timedelta(minutes=30*i)).isoformat(),"duration":25,"price_revision":1} for i in range(4)],"Asia/Tehran","en")
            state={"status":"CREATED","captures":0,"valid":True}
            unit={"custom_id":local["id"],"payee":{"merchant_id":"MERCHANT"},"amount":{"currency_code":"EUR","value":"4.00"}}
            def remote(path,body=None,**kw):
                if path=="/v1/oauth2/token":return {"access_token":"fake"}
                if path=="/v2/checkout/orders":
                    self.assertEqual(body["purchase_units"][0]["custom_id"],local["id"])
                    self.assertEqual(body["purchase_units"][0]["amount"]["value"],"4.00")
                    return {"id":"REMOTE","links":[{"rel":"approve","href":"https://www.sandbox.paypal.com/checkoutnow?token=REMOTE"}]}
                if path=="/v2/checkout/orders/REMOTE/capture":
                    self.assertEqual(kw["request_id"],p.request_key(local["id"],"capture"))
                    state.update(status="COMPLETED",captures=state["captures"]+1)
                    unit["payments"]={"captures":[{"id":"CAP","status":"COMPLETED","final_capture":True,"amount":{"currency_code":"EUR","value":"4.00"}}]}
                    return {}
                if path=="/v2/checkout/orders/REMOTE":
                    return {"id":"REMOTE","intent":"CAPTURE","status":state["status"],"purchase_units":[unit]}
                if path=="/v1/notifications/verify-webhook-signature":
                    return {"verification_status":"SUCCESS" if state["valid"] else "FAILURE"}
                self.fail(path)
            event={"id":"E1","event_type":"PAYMENT.CAPTURE.COMPLETED","resource":{"id":"CAP","supplementary_data":{"related_ids":{"order_id":"REMOTE"}}}}
            headers={k:"fixture" for k in ("PAYPAL-AUTH-ALGO","PAYPAL-CERT-URL","PAYPAL-TRANSMISSION-ID","PAYPAL-TRANSMISSION-SIG","PAYPAL-TRANSMISSION-TIME")}
            with patch.object(p,"request",side_effect=remote):
                self.assertEqual(p.create(s,"a",local["id"],"example.test")["provider_order"],"REMOTE")
                self.assertEqual(p.create(s,"a",local["id"],"example.test")["provider_order"],"REMOTE")
                self.assertEqual(p.capture(s,"a",local["id"])["state"],"held")
                self.assertEqual(s.mine("a"),[])
                state["status"]="APPROVED"
                paid=p.capture(s,"a",local["id"])
                ids=[x["booking_id"] for x in paid["lessons"]]
                self.assertEqual(paid["state"],"confirmed")
                self.assertEqual(len(set(ids)),4)
                self.assertTrue(all(ids))
                self.assertEqual(p.capture(s,"a",local["id"])["state"],"confirmed")
                self.assertEqual(state["captures"],1)
                state["valid"]=False
                with self.assertRaises(PermissionError):p.webhook(s,event,headers)
                state["valid"]=True
                for _ in range(2):
                    self.assertEqual(p.webhook(s,event,headers)["state"],"confirmed")
                self.assertEqual(len(s.mine("a")),4)
                self.assertEqual(ids,[x["booking_id"] for x in orders.get(s,"a",local["id"])["lessons"]])
