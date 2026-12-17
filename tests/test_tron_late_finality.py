"""Offline payment reconciliation; chain and receipts are test doubles."""
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from masi import crypto, crypto_chain as chain, orders
from masi.lifecycle import LifecycleSchedule
from masi.scheduling import Conflict, TEHRAN

HOST = 'masienglish.ir'
CONTRACT, DECIMALS = chain.TOKENS['tron']
DEST = chain.from_raw('tron', bytes([11]) * 20)
SENDER = chain.from_raw('tron', bytes([22]) * 20)
OTHER = chain.from_raw('tron', bytes([33]) * 20)
TX = 'a' * 64


class LateFinalizedTronTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = LifecycleSchedule(Path(tmp.name) / 'schedule.sqlite3')
        self.time = datetime(2030, 1, 1, 12, tzinfo=TEHRAN)
        self.start = self.time + timedelta(days=2)
        self.s.set_window(self.start, self.start + timedelta(hours=4), True)
        self.s.set_prices({'25': {'amount': '10'}, '50': {'amount': '20'}})
        pm = patch.object(self.s, '_now', side_effect=lambda supplied: (supplied or self.time).timestamp())
        pm.start()
        self.addCleanup(pm.stop)
        pm = patch.object(chain, 'decimals', return_value=DECIMALS)
        pm.start()
        self.addCleanup(pm.stop)
        pm = patch.object(crypto, '_receipt')
        self.receipt = pm.start()
        self.addCleanup(pm.stop)
        crypto.configure(self.s, 1, dict(network='tron', enabled=True, destination=DEST, contract=CONTRACT, revision=0))

    def invoice(self, who='learner', offset=0, proved=True, sender=SENDER):
        o = orders.create(self.s, who, 'new', [{'start':(self.start+timedelta(minutes=offset)).isoformat(),'duration':25,'price_revision':1}], 'Asia/Tehran', 'en')
        v = crypto.issue(self.s,o['id'],who,'tron',HOST)
        if proved:
            with patch.object(chain,'recover',return_value=sender):
                crypto.prove(self.s,o['id'],who,HOST,'fixture')
        return v['order'], v['invoice']

    def submit(self, order, who='learner'):
        return crypto.submit(self.s,order['id'],who,TX,HOST)['checks'][0]['id']

    def check(self, cid, inv, stamp, *, units=None, sender=SENDER, state='final'):
        item = dict(index=2, contract=CONTRACT, destination=DEST, units=units or inv['units'], sender=sender)
        proof = dict(state=state, stamp=stamp, logs=[item], reason='not_final_or_not_found')
        with patch.object(chain,'inspect',return_value=proof):
            crypto.check_one(self.s,cid)

    def state(self,o,who='learner'):
        return crypto.status(self.s,o['id'],who,HOST)

    def count(self, table):
        with self.s.connect() as db:
            return db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]

    def test_invoice_opens_one_hour_window_without_extending_on_reload(self):
        item={'start':self.start.isoformat(),'duration':25,'price_revision':1}
        preliminary=orders.create(self.s,'learner','ttl',[item],'Asia/Tehran','en')
        self.assertEqual(preliminary['expires'],int(self.time.timestamp())+900)
        self.time+=timedelta(minutes=6)
        issued=crypto.issue(self.s,preliminary['id'],'learner','tron',HOST)
        self.assertEqual(issued['order']['expires'],issued['invoice']['created']+3600)
        self.time+=timedelta(minutes=54)
        self.assertEqual(crypto.issue(self.s,preliminary['id'],'learner','tron',HOST)['order']['expires'],
                         issued['order']['expires'])
        with self.assertRaises(Conflict):
            orders.create(self.s,'other','still-blocked',[item],'Asia/Tehran','en')
        self.time+=timedelta(minutes=6)
        self.assertEqual(self.state(preliminary)['order']['state'],'expired')
        self.assertEqual(orders.create(self.s,'other','released',[item],'Asia/Tehran','en')['state'],'held')

    def test_invoice_never_extends_past_first_lesson_or_revives_order(self):
        self.time=self.start.replace(hour=23,minute=45)-timedelta(days=1)
        self.start=self.start.replace(hour=0,minute=0)
        self.s.set_window(self.start,self.start+timedelta(hours=1),True)
        item={'start':self.start.isoformat(),'duration':25,'price_revision':1}
        preliminary=orders.create(self.s,'learner','close-by',[item],'Asia/Tehran','en')
        state=crypto.issue(self.s,preliminary['id'],'learner','tron',HOST)
        self.assertEqual(state['order']['expires'],int(self.start.timestamp()))
        preliminary=orders.create(self.s,'other','expired-before-issue',
            [{'start':(self.start+timedelta(minutes=30)).isoformat(),'duration':25,'price_revision':1}],'Asia/Tehran','en')
        self.time+=timedelta(minutes=15)
        with self.assertRaisesRegex(Conflict,'order_not_held'):
            crypto.issue(self.s,preliminary['id'],'other','tron',HOST)

    def test_on_time_confirmed_late_awaits_owner_and_never_resurrects_hold(self):
        o, inv = self.invoice()
        cid = self.submit(o)
        self.check(cid,inv,o['expires']-1,state='checking')
        self.assertEqual(self.state(o)['checks'][0]['state'],'checking')
        self.assertEqual(self.count('crypto_transfers'),0)
        self.time += timedelta(seconds=crypto.INVOICE_TTL+1)
        # Another student can hold the slot immediately; review cannot preempt it.
        replacement = orders.create(self.s,'other','replacement',[{'start':self.start.isoformat(),'duration':25,'price_revision':1}],'Asia/Tehran','en')
        self.check(cid,inv,o['expires']-1)
        s = self.state(o)
        self.assertEqual((s['order']['state'],s['order']['payment_state']),('expired','review'))
        self.assertEqual(s['checks'][0]['reason'],crypto.RECONCILE)
        self.assertEqual(self.count('crypto_transfers'),1)
        self.assertEqual(self.state(replacement,'other')['order']['state'],'held')
        self.assertEqual(self.count('package_credits'),0)
        self.receipt.assert_not_called()
        self.assertTrue(crypto.owner_status(self.s)['checks'][0]['reconcile_proved'])
        self.check(cid,inv,o['expires']-1)  # Durable proof preserved on retries.
        self.assertEqual(self.state(o)['checks'][0]['reason'],crypto.RECONCILE)
        for action in ('approve','reject'):
            with self.assertRaisesRegex(Conflict,'record_resolution_without_booking'):
                crypto.review(self.s,cid,1,action,'offline note')
        crypto.review(self.s,cid,1,'resolve','Contacted learner; follow-up recorded.')
        self.assertEqual(self.state(o)['checks'][0]['reason'],'owner_resolved')
        self.assertEqual(self.state(o)['order']['state'],'expired')
        self.assertEqual(self.count('crypto_transfers'),1)
        self.receipt.assert_not_called()
        self.assertEqual(crypto.owner_status(self.s)['checks'][0]['reason'],crypto.RECONCILE)

    def test_actual_late_transfer_does_not_claim_event(self):
        o, inv = self.invoice()
        cid = self.submit(o)
        self.time += timedelta(seconds=crypto.INVOICE_TTL+1)
        self.check(cid,inv,o['expires']+1)
        self.assertEqual(self.state(o)['checks'][0]['reason'],'late_or_closed_order')
        self.assertEqual(self.count('crypto_transfers'),0)

    def test_submission_to_other_invoice_cannot_reuse_proof(self):
        o, inv = self.invoice()
        cid = self.submit(o)
        self.time += timedelta(seconds=crypto.INVOICE_TTL+1)
        self.check(cid,inv,o['expires']-1)
        other, inv2 = self.invoice('other',30)
        other_cid = self.submit(other,'other')
        self.check(other_cid,inv2,o['expires']-1)
        self.assertEqual(self.state(other,'other')['checks'][0]['reason'],'transfer_already_used')
        self.assertEqual(self.count('crypto_transfers'),1)

    def test_uncertain_ownership_does_not_claim_transfer(self):
        o, inv = self.invoice()
        other, inv2 = self.invoice('other',30,proved=False)
        cid = self.submit(o)
        cid2 = self.submit(other,'other')
        self.time += timedelta(seconds=crypto.INVOICE_TTL+1)
        self.check(cid,inv,o['expires']-1)
        self.check(cid2,inv2,o['expires']-1)
        self.assertEqual(self.state(o)['checks'][0]['reason'],crypto.UNATTRIBUTED)
        self.assertEqual(self.state(other,'other')['checks'][0]['reason'],crypto.UNATTRIBUTED)
        self.assertEqual(self.count('crypto_transfers'),0)
        self.receipt.assert_not_called()

    def test_wrong_amount_never_recorded_as_on_time_payment(self):
        o, inv = self.invoice()
        cid = self.submit(o)
        self.time += timedelta(seconds=crypto.INVOICE_TTL+1)
        self.check(cid,inv,o['expires']-1,units=str(int(inv['units'])-1))
        self.assertEqual(self.state(o)['checks'][0]['reason'],'underpaid')
        self.assertEqual(self.count('crypto_transfers'),0)

    def test_finalized_before_expiry_regular_settlement_unchanged(self):
        o, inv = self.invoice()
        cid = self.submit(o)
        self.check(cid,inv,inv['created'])
        self.assertEqual(self.state(o)['order']['state'],'confirmed')
        self.assertEqual(self.count('crypto_transfers'),1)
        self.receipt.assert_called_once()
