import os
import unittest
from datetime import datetime, timedelta, time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from eth_hash.auto import keccak
from eth_keys import keys

from masi import crypto_payments as crypto, orders, paypal_sandbox
from masi.lifecycle import LifecycleSchedule
from masi.scheduling import TEHRAN, Conflict

class CryptoPaymentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s=LifecycleSchedule(Path(self.tmp.name)/"schedule.sqlite3")
        self.now=datetime.now(TEHRAN).replace(microsecond=0)
        day=self.now.date()+timedelta(days=2)
        self.start=datetime.combine(day,time(10,0),TEHRAN)
        self.start2=self.start+timedelta(days=2)
        for start in (self.start,self.start2):
            self.s.set_window(start,start+timedelta(hours=3),True)
        self.s.set_prices({"25":{"amount":"10","currency":"USD"},"50":{"amount":"18","currency":"USD"}})
        self.env=patch.dict(os.environ,{"MASI_TRONGRID_API_KEY":"fixture-key","MASI_BSC_RPC_URL":"https://rpc.example.test"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.key=keys.PrivateKey((42).to_bytes(32,"big"))
        self.sender_tron=crypto.tron_address(b"\x41"+keccak(self.key.public_key.to_bytes())[-20:])
        self.sender_bsc="0x"+keccak(self.key.public_key.to_bytes())[-20:].hex()
        self.receive_tron=crypto.tron_address(b"\x41"+bytes.fromhex("11"*20))
        self.receive_tron2=crypto.tron_address(b"\x41"+bytes.fromhex("22"*20))
        self.receive_bsc="0x"+"33"*20
    def order(self, token="order-1", start=None):
        start=start or self.start
        items=[{"start":start.isoformat(),"duration":25,"price_revision":1},
               {"start":(start+timedelta(hours=1)).isoformat(),"duration":50,"price_revision":1}]
        return orders.create(self.s,"student",token,items,"Europe/Berlin","en",now=self.now)
    def configure(self,network,address,enabled=True):
        contract=crypto.TRON_USDT if network==crypto.TRON else crypto.BSC_USDT
        with patch.object(crypto,"probe",return_value={"ok":True}):
            return crypto.configure(self.s,"owner-1",{"network":network,"enabled":enabled,
                "receive_address":address,"token_contract":contract})
    def tron_event(self,txid,*,amount="28000000",address=None,contract=None,stamp=None,index=7):
        return {"network":crypto.TRON,"txid":txid,"event_index":index,
            "contract":"0x"+crypto.tron_payload(contract or crypto.TRON_USDT)[-20:].hex(),
            "from":"0x"+crypto.tron_payload(self.sender_tron)[-20:].hex(),
            "to":"0x"+crypto.tron_payload(address or self.receive_tron)[-20:].hex(),
            "amount_units":amount,"stamp":int(stamp or datetime.now(TEHRAN).timestamp()),"block":"12345"}
    def sign(self,message,network):
        prefix=b"\x19TRON Signed Message:\n" if network==crypto.TRON else b"\x19Ethereum Signed Message:\n"
        raw=message.encode("utf-8")
        digest=keccak(prefix+str(len(raw)).encode("ascii")+raw)
        return "0x"+self.key.sign_msg_hash(digest).to_bytes().hex()
    def submit_signed(self,order,intent,txid,event):
        challenge=crypto.issue_challenge(self.s,"student",order["id"],self.sender_tron)
        signature=self.sign(challenge["message"],crypto.TRON)
        sub=crypto.submit(self.s,"student",order["id"],crypto.TRON,txid,
            sender=self.sender_tron,signature=signature,challenge_id=challenge["challenge_id"])
        with patch.object(crypto,"_evidence",return_value={"state":"final","events":[event],
            "stamp":event["stamp"],"block":event["block"],"success":True}):
            return crypto.process_submission(self.s,sub["id"])
    def test_networks_default_off_and_no_destination_defaults(self):
        data=crypto.config_status(self.s,include_history=True)
        self.assertFalse(data["networks"]["tron"]["enabled"])
        self.assertFalse(data["networks"]["bsc"]["enabled"])
        self.assertEqual(data["networks"]["tron"]["receive_address"],"")
        self.assertEqual(data["networks"]["bsc"]["receive_address"],"")
        self.assertEqual(crypto.active_networks(self.s),{})
    def test_decimal_units_and_exact_1_to_1_snapshot(self):
        self.assertEqual(crypto._decimal_units("10.25",6),10250000)
        self.assertEqual(crypto._decimal_units("10.25",18),10250000000000000000)
        with self.assertRaises(ValueError):
            crypto._decimal_units("0.0000001",6)
        order=self.order()
        self.configure(crypto.TRON,self.receive_tron)
        intent=crypto.create_intent(self.s,"student",order["id"],crypto.TRON)
        self.assertEqual(intent["amount"],"28")
        self.assertEqual(intent["amount_units"],"28000000")
        self.assertEqual(intent["currency"],"USDT")
        self.assertTrue(intent["qr_data_uri"].startswith("data:image/svg+xml;base64,"))
        self.assertEqual(intent["fee_policy"],"Sender pays network fee separately; invoice amount is not reduced")
        self.configure(crypto.TRON,self.receive_tron2)
        state=crypto.order_state(self.s,"student",order["id"])
        self.assertEqual(state["crypto_intent"]["destination"],self.receive_tron)
        self.assertEqual(len(state["order"]["lessons"]),2)
        with self.s.connect() as db:
            history=db.execute("SELECT revision,receive_address FROM crypto_config_history WHERE network='tron' ORDER BY revision").fetchall()
        self.assertEqual([x["receive_address"] for x in history],[self.receive_tron,self.receive_tron2])
    def test_switch_network_keeps_one_order_and_one_active_intent(self):
        order=self.order()
        self.configure(crypto.TRON,self.receive_tron)
        self.configure(crypto.BSC,self.receive_bsc)
        first=crypto.create_intent(self.s,"student",order["id"],crypto.TRON)
        second=crypto.create_intent(self.s,"student",order["id"],crypto.BSC)
        self.assertEqual(first["amount_units"],"28000000")
        self.assertEqual(second["amount_units"],str(28*10**18))
        with self.s.connect() as db:
            rows=db.execute("SELECT version,network,status FROM crypto_order_intents WHERE order_id=? ORDER BY version",(order["id"],)).fetchall()
            count=db.execute("SELECT COUNT(*) FROM class_orders WHERE id=?",(order["id"],)).fetchone()[0]
        self.assertEqual(count,1)
        self.assertEqual([(x["network"],x["status"]) for x in rows],[("tron","superseded"),("bsc","active")])
        self.assertEqual(crypto.order_state(self.s,"student",order["id"])["crypto_intent"]["network"],"bsc")
    def test_auto_settlement_requires_one_time_sender_signature_and_final_transfer(self):
        order=self.order()
        self.configure(crypto.TRON,self.receive_tron)
        intent=crypto.create_intent(self.s,"student",order["id"],crypto.TRON)
        txid="ab"*32
        event=self.tron_event(txid)
        result=self.submit_signed(order,intent,txid,event)
        self.assertEqual(result["status"],"paid")
        with self.s.connect() as db:
            self.assertEqual(db.execute("SELECT used FROM crypto_challenges WHERE order_id=?",(order["id"],)).fetchone()["used"],1)
        paid=orders.get(self.s,"student",order["id"])
        self.assertEqual(paid["state"],"confirmed")
        self.assertEqual(len(self.s.mine("student")),2)
        with self.s.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM crypto_transfers").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM admin_events WHERE kind='payment'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM admin_events WHERE kind='student_receipt'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM admin_events WHERE kind='booking'").fetchone()[0],2)
        # Re-submitting the same event returns the existing result and cannot duplicate bookings.
        again=crypto.submit(self.s,"student",order["id"],crypto.TRON,txid)
        self.assertEqual(again["status"],"paid")
        self.assertEqual(len(self.s.mine("student")),2)
    def test_missing_signature_goes_to_owner_review_and_manual_accept_is_atomic(self):
        order=self.order()
        self.configure(crypto.TRON,self.receive_tron)
        intent=crypto.create_intent(self.s,"student",order["id"],crypto.TRON)
        txid="cd"*32
        event=self.tron_event(txid)
        sub=crypto.submit(self.s,"student",order["id"],crypto.TRON,txid)
        with patch.object(crypto,"_evidence",return_value={"state":"final","events":[event],"stamp":event["stamp"],"block":event["block"],"success":True}):
            result=crypto.process_submission(self.s,sub["id"])
        self.assertEqual(result["status"],"review")
        self.assertEqual(result["reason"],"sender_signature_required")
        queue=crypto.review_queue(self.s)
        self.assertEqual(len(queue),1)
        self.assertEqual(queue[0]["expected_amount"],"28")
        decision=crypto.review_decision(self.s,sub["id"],"owner-1","approve","checked wallet receipt")
        self.assertEqual(decision["status"],"paid")
        self.assertEqual(orders.get(self.s,"student",order["id"])["state"],"confirmed")
        self.assertEqual(len(self.s.mine("student")),2)
        with self.s.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM admin_events WHERE kind='student_receipt'").fetchone()[0],1)
    def test_wrong_token_underpayment_overpayment_and_late_payment_require_review(self):
        for suffix,kwargs,reason in (
            ("wrong-token",{"contract":"0x"+"44"*20},"wrong_token_or_contract"),
            ("low",{"amount":"27999999"},"amount_too_low"),
            ("high",{"amount":"28000001"},"amount_too_high"),
            ("late",{"stamp":int(self.now.timestamp())+1200},"late_payment"),
        ):
            with self.subTest(suffix=suffix):
                order=self.order(token=suffix,start=self.start if suffix=="wrong-token" else self.start2)
                self.configure(crypto.TRON,self.receive_tron)
                intent=crypto.create_intent(self.s,"student",order["id"],crypto.TRON)
                txid=(suffix.encode().hex()+"0"*64)[:64]
                event=self.tron_event(txid,**kwargs)
                sub=crypto.submit(self.s,"student",order["id"],crypto.TRON,txid)
                with patch.object(crypto,"_evidence",return_value={"state":"final","events":[event],"stamp":event["stamp"],"block":event["block"],"success":True}):
                    result=crypto.process_submission(self.s,sub["id"])
                self.assertEqual(result["status"],"review")
                self.assertEqual(result["reason"],reason)
                self.assertEqual(self.s.mine("student"),[])
                orders.cancel(self.s,"student",order["id"])
    def test_bsc_receipt_waits_for_finalized_block_and_parses_transfer(self):
        txid="0x"+"aa"*32
        topic=lambda addr:"0x"+"0"*24+addr.lower().removeprefix("0x")
        log={"address":crypto.BSC_USDT,"topics":[crypto.TRANSFER_TOPIC,topic(self.sender_bsc),topic(self.receive_bsc)],
             "data":"0x"+format(28*10**18,"064x"),"logIndex":"0x4"}
        receipt={"transactionHash":txid,"status":"0x1","blockNumber":"0x10","logs":[log]}
        tx={"hash":txid,"to":crypto.BSC_USDT}
        with patch.object(crypto,"_rpc",side_effect=[receipt,tx,{"number":"0xf"}]):
            pending=crypto._bsc_evidence(txid)
        self.assertEqual(pending["state"],"checking")
        stamp=int(datetime.now(TEHRAN).timestamp())
        with patch.object(crypto,"_rpc",side_effect=[receipt,tx,{"number":"0x10"},{"timestamp":hex(stamp)}]):
            final=crypto._bsc_evidence(txid)
        self.assertEqual(final["state"],"final")
        self.assertEqual(final["events"][0]["event_index"],4)
        self.assertEqual(final["events"][0]["amount_units"],str(28*10**18))
        self.assertTrue(crypto._same_address(crypto.BSC,final["events"][0]["to"],self.receive_bsc))
    def test_tron_solidified_receipt_parses_transfer_logs_without_prefix(self):
        txid="ef"*32
        sender_hex=crypto.tron_payload(self.sender_tron)[-20:].hex()
        dest_hex=crypto.tron_payload(self.receive_tron)[-20:].hex()
        contract_hex=crypto.tron_payload(crypto.TRON_USDT).hex()
        log={"address":contract_hex,"topics":[crypto.TRANSFER_TOPIC.removeprefix("0x"),
             "0"*24+sender_hex,"0"*24+dest_hex],"data":format(28000000,"064x")}
        info={"id":txid,"receipt":{"result":"SUCCESS"},"blockTimeStamp":int(datetime.now().timestamp()*1000),
              "blockNumber":123,"log":[log]}
        with patch.object(crypto,"_tron_post",side_effect=[{"txID":txid},info]):
            final=crypto._tron_evidence(txid)
        self.assertEqual(final["state"],"final")
        self.assertEqual(final["events"][0]["event_index"],0)
        self.assertEqual(final["events"][0]["amount_units"],"28000000")
        self.assertTrue(crypto._same_address(crypto.TRON,final["events"][0]["to"],self.receive_tron))
    def test_duplicate_transfer_event_cannot_pay_two_orders(self):
        order1=self.order("first",self.start)
        self.configure(crypto.TRON,self.receive_tron)
        intent1=crypto.create_intent(self.s,"student",order1["id"],crypto.TRON)
        txid="99"*32
        event=self.tron_event(txid)
        result=self.submit_signed(order1,intent1,txid,event)
        self.assertEqual(result["status"],"paid")
        order2=self.order("second",self.start2)
        intent2=crypto.create_intent(self.s,"student",order2["id"],crypto.TRON)
        challenge=crypto.issue_challenge(self.s,"student",order2["id"],self.sender_tron)
        signature=self.sign(challenge["message"],crypto.TRON)
        duplicate=crypto.submit(self.s,"student",order2["id"],crypto.TRON,txid,
            sender=self.sender_tron,signature=signature,challenge_id=challenge["challenge_id"])
        with patch.object(crypto,"_evidence",return_value={"state":"final","events":[event],"stamp":event["stamp"],"block":event["block"],"success":True}):
            checked=crypto.process_submission(self.s,duplicate["id"])
        self.assertEqual(checked["status"],"review")
        self.assertEqual(checked["reason"],"transfer_already_used")
        self.assertEqual(orders.get(self.s,"student",order2["id"])["state"],"held")
        self.assertEqual(len(self.s.mine("student")),2)
    def test_owner_only_settings_and_contract_allowlist(self):
        self.configure(crypto.TRON,self.receive_tron)
        with self.assertRaises(ValueError):
            crypto.configure(self.s,"owner-1",{"network":"tron","enabled":True,
                "receive_address":self.receive_tron,"token_contract":"T-fake-contract"})

    def test_late_exact_payment_can_be_manually_accepted_if_slots_remain_free(self):
        order=self.order()
        self.configure(crypto.TRON,self.receive_tron)
        intent=crypto.create_intent(self.s,"student",order["id"],crypto.TRON)
        txid="77"*32
        event=self.tron_event(txid,stamp=order["expires"]+1)
        sub=crypto.submit(self.s,"student",order["id"],crypto.TRON,txid)
        with patch.object(crypto,"_evidence",return_value={"state":"final","events":[event],"stamp":event["stamp"],"block":event["block"],"success":True}):
            checked=crypto.process_submission(self.s,sub["id"])
        self.assertEqual(checked["status"],"review")
        self.assertEqual(checked["reason"],"late_payment")
        with self.s.write() as db:
            db.execute("UPDATE class_orders SET state='expired' WHERE id=?",(order["id"],))
        decision=crypto.review_decision(self.s,sub["id"],"owner-1","approve","late transfer; slots checked")
        self.assertEqual(decision["status"],"paid")
        self.assertEqual(orders.get(self.s,"student",order["id"])["state"],"confirmed")
        self.assertEqual(len(self.s.mine("student")),2)

    def test_concurrent_worker_delivery_confirms_once(self):
        order=self.order()
        self.configure(crypto.TRON,self.receive_tron)
        intent=crypto.create_intent(self.s,"student",order["id"],crypto.TRON)
        txid="88"*32
        event=self.tron_event(txid)
        challenge=crypto.issue_challenge(self.s,"student",order["id"],self.sender_tron)
        signature=self.sign(challenge["message"],crypto.TRON)
        sub=crypto.submit(self.s,"student",order["id"],crypto.TRON,txid,
            sender=self.sender_tron,signature=signature,challenge_id=challenge["challenge_id"])
        evidence={"state":"final","events":[event],"stamp":event["stamp"],"block":event["block"],"success":True}
        with patch.object(crypto,"_evidence",return_value=evidence):
            with ThreadPoolExecutor(2) as pool:
                results=list(pool.map(lambda _:crypto.process_submission(self.s,sub["id"]),range(2)))
        self.assertEqual([x["status"] for x in results],["paid","paid"])
        self.assertEqual(len(self.s.mine("student")),2)
        with self.s.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM crypto_transfers").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM admin_events WHERE kind='student_receipt'").fetchone()[0],1)

    def test_bsc_personal_sign_recovery(self):
        message="Masi English BSC challenge"
        signature=self.sign(message,crypto.BSC)
        self.assertEqual(crypto._recover_sender(crypto.BSC,message,signature),self.sender_bsc)


    def test_paypal_and_crypto_cannot_create_parallel_payment_attempts(self):
        order=self.order()
        self.configure(crypto.TRON,self.receive_tron)
        crypto.create_intent(self.s,"student",order["id"],crypto.TRON)
        with patch.object(paypal_sandbox,"config",return_value={"CLIENT_ID":"x","CLIENT_SECRET":"x","MERCHANT_ID":"x","WEBHOOK_ID":"x"}):
            with self.assertRaises(Conflict):
                paypal_sandbox.create(self.s,"student",order["id"],"masienglish.ir")
        other=self.order("paypal-order",self.start2)
        paypal_sandbox.initialize(self.s)
        with self.s.write() as db:
            db.execute("INSERT INTO paypal_sandbox_orders VALUES(?,?,?)",(other["id"],"REMOTE-1","https://www.sandbox.paypal.com/checkoutnow?token=REMOTE-1"))
        with self.assertRaises(Conflict):
            crypto.create_intent(self.s,"student",other["id"],crypto.TRON)

    def test_no_float_path(self):
        with self.assertRaises(ValueError):
            crypto._decimal_units("1.0000000001",6)
        with self.assertRaises(TypeError):
            crypto._decimal_units(1.1,6)
        self.assertEqual(crypto._format_units(10000000000000000001,18),"10.000000000000000001")

if __name__=="__main__":
    unittest.main()
