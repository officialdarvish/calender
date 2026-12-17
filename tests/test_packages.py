import concurrent.futures
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from decimal import Decimal
from masi import orders, packages
from masi.lifecycle import LifecycleSchedule
from masi.scheduling import TEHRAN, Conflict

class PackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=LifecycleSchedule(Path(self.tmp.name)/'schedule.sqlite3')
        self.now=datetime(2027,1,1,10,tzinfo=TEHRAN)
        self.slot=self.now+timedelta(days=2)
        for i in range(8):
            a=self.slot+timedelta(days=i)
            self.s.set_window(a,a+timedelta(hours=4),True)
        with self.s.write() as db:
            vals={d:{k:None for k in group} for d,group in packages.prices(db).items()}
            vals['25'].update({'10':'100','custom':'9.99'});vals['50'].update({'10':'200','30':'500','custom':'15'})
            packages.set_prices(db,vals)
    def create(self,student='a',token='p',duration=25,count=10,kind='fixed',times=(),rev=1):
        return orders.create_package(self.s,student,token,dict(duration=duration,count=count,kind=kind,revision=rev),[x.isoformat() for x in times],'Asia/Tehran','en',now=self.now)
    def pay(self,o,reference='ref',event='evt',amount=None,now=None):
        return orders.settle_verified(self.s,o['id'],'fixture',event,reference,amount or o['total'],'USD',now=now or self.now)
    def wallet(self,student='a'):
        with self.s.connect() as db:return packages.credits(db,student)
    def book(self,o,start,token='b',student='a',now=None):
        return packages.reserve(self.s,student,o['id'],token,start,'Asia/Tehran','en',now=now or self.now)
    def test_skip_payment_idempotency_and_credit_booking(self):
        o=self.create();self.assertEqual(o['total'],'100');self.assertEqual(o['lessons'],[]);self.assertEqual(self.wallet(),[])
        self.assertEqual(self.create()['id'],o['id']);self.assertEqual(self.pay(o)['package']['remaining'],10)
        self.pay(o,event='duplicate');self.pay(o,reference='other',event='other')
        self.assertEqual(self.wallet()[0]['remaining'],10)
        b=self.book(o,self.slot);self.assertEqual(self.book(o,self.slot),b);self.assertEqual(self.wallet()[0]['remaining'],9)
        with self.assertRaises(PermissionError):self.book(o,self.slot+timedelta(hours=1),student='b')
        self.assertEqual(self.s.mine('a')[0]['package_id'],o['id'])
    def test_paid_preselected_and_remaining(self):
        o=self.create(duration=50,times=[self.slot,self.slot+timedelta(days=1)])
        self.assertEqual(self.s.mine('a'),[]);self.assertEqual(self.s.state(self.slot+timedelta(minutes=30),25,now=self.now),'reserved')
        self.assertEqual(self.pay(o)['package']['remaining'],8)
        self.assertEqual(len(self.s.mine('a')),2)
        self.assertEqual(self.s.state(self.slot+timedelta(hours=1),25,now=self.now),'free')
    def test_price_custom_missing_revision_and_old_orders(self):
        self.assertEqual(self.create(kind='custom',count=5)['total'],'49.95')
        with self.assertRaisesRegex(Conflict,'price_unannounced'):self.create(token='unpriced',count=15,rev=0)
        with self.assertRaisesRegex(Conflict,'price_changed'):self.create(token='revision',rev=0)
        with self.assertRaises(ValueError):self.create(token='single',count=1)
        with self.assertRaises(ValueError):self.create(token='wrong',count=4,kind='custom')
        self.s.set_prices({'25':{'amount':'15'},'50':{'amount':'30'}})
        legacy=orders.create(self.s,'old','legacy',[{'start':self.slot.isoformat(),'duration':25,'price_revision':1}],'Asia/Tehran','en',now=self.now)
        self.assertNotIn('package',self.pay(legacy,reference='old',event='old'));self.assertEqual(self.wallet('old'),[])
    def test_expired_wrong_or_unverified_does_not_grant(self):
        o=self.create();self.pay(o,amount='9');self.assertEqual(self.wallet(),[])
        o=self.create(token='expired');self.pay(o,event='late',reference='late',now=self.now+timedelta(minutes=16));self.assertEqual(self.wallet(),[])
    def test_trial_one_only_and_shared_grid(self):
        answers={'goal':'Conversation','level':'B1','age':'Adult'}
        def attempt(t):
            try:return packages.trial(self.s,'new',t,'Asia/Tehran','en',answers,now=self.now)
            except Conflict:return None
        with concurrent.futures.ThreadPoolExecutor(2) as pool:out=list(pool.map(attempt,[self.slot,self.slot+timedelta(minutes=30)]))
        self.assertEqual(sum(x is not None for x in out),1)
        b=self.s.mine('new')[0];self.assertTrue(b['trial']);self.assertEqual(b['duration'],20);self.assertEqual(b['price']['amount'],'0');self.assertEqual(self.wallet('new'),[])
        self.s.cancel('new',b['id'],now=self.now)
        self.assertIsNone(attempt(self.slot+timedelta(days=1)))
        with self.assertRaises(Conflict):packages.trial(self.s,'today',self.now+timedelta(hours=2),'Asia/Tehran','en',answers,now=self.now)
        o=self.create(student='paid');self.pay(o)
        with self.assertRaisesRegex(Conflict,'trial_ineligible'):packages.trial(self.s,'paid',self.slot,'Asia/Tehran','en',answers,now=self.now)
    def test_configurable_questions_and_validation(self):
        with self.s.write() as db:
            q=packages.questions(db,'en');q[1]['options']=['Configured level'];packages.set_questions(db,'en',q)
        with self.assertRaises(ValueError):packages.trial(self.s,'new',self.slot,'UTC','en',dict(goal='Goal',level='Other',age='Adult'),now=self.now)
        self.assertIsInstance(packages.trial(self.s,'new',self.slot,'UTC','en',dict(goal='Goal',level='Configured level',age='Adult'),now=self.now),int)
    def test_policy_independent_12_hour_boundary_and_no_show(self):
        o=self.create();self.pay(o);second=self.create(token='other');self.pay(second,event='other',reference='other')
        b=self.book(o,self.slot,'one');b2=self.book(o,self.slot+timedelta(days=4),'two');b3=self.book(second,self.slot+timedelta(days=5),'three')
        self.s.reserve('a','early',self.slot+timedelta(days=1),25,move_id=b,now=self.slot-timedelta(hours=12))
        self.s.reserve('a','late1',self.slot+timedelta(days=2),25,move_id=b,now=self.slot+timedelta(days=1)-timedelta(hours=1))
        self.s.reserve('a','late2',self.slot+timedelta(days=3),25,move_id=b,now=self.slot+timedelta(days=2)-timedelta(hours=1))
        with self.assertRaisesRegex(Conflict,'late_move_fee_required:5.00 USD'):
            self.s.reserve('a','late3',self.slot+timedelta(days=6),25,move_id=b,now=self.slot+timedelta(days=3)-timedelta(hours=1))
        self.s.cancel('a',b,now=self.slot+timedelta(days=3)-timedelta(hours=1))
        self.s.cancel('a',b,now=self.slot+timedelta(days=3)-timedelta(hours=1))
        packages.mark_no_show(self.s,b2,now=self.slot+timedelta(days=4,hours=1))
        credits={p['order_id']:p for p in self.wallet()};self.assertEqual(credits[o['id']]['remaining'],9);self.assertEqual(credits[o['id']]['late_moves'],2);self.assertEqual(credits[o['id']]['late_cancels'],2);self.assertEqual(credits[second['id']]['late_cancels'],0)
        self.s.cancel('a',b3,now=self.slot+timedelta(days=5)-timedelta(hours=12))
        self.assertEqual({p['order_id']:p for p in self.wallet()}[second['id']]['remaining'],10)
    def test_concurrent_credit_consumption(self):
        o=self.create(count=5,kind='custom');self.pay(o)
        def book(i):
            try:return self.book(o,self.slot+timedelta(days=i),str(i))
            except Conflict:return None
        with concurrent.futures.ThreadPoolExecutor(6) as pool:r=list(pool.map(book,range(6)))
        self.assertEqual(sum(x is not None for x in r),5);self.assertEqual(self.wallet()[0]['remaining'],0)

    def test_paid_late_move_request_and_teacher_approval(self):
        o=self.create();self.pay(o);b=self.book(o,self.slot)
        self.s.reserve('a','first',self.slot+timedelta(days=1),25,move_id=b,now=self.slot-timedelta(hours=1))
        self.s.reserve('a','second',self.slot+timedelta(days=2),25,move_id=b,now=self.slot+timedelta(days=1)-timedelta(hours=1))
        clock=self.slot+timedelta(days=2)-timedelta(hours=1);target=self.slot+timedelta(days=3)
        r=packages.request_late_move(self.s,'a',b,target,'UTC','en',now=clock)
        self.assertEqual(r['fee'],'5.00');self.assertEqual(r['state'],'pending')
        self.assertEqual(self.s.mine('a')[0]['start'],int((self.slot+timedelta(days=2)).timestamp()))
        with self.assertRaises(PermissionError):packages.request_late_move(self.s,'b',b,target,'UTC','en',now=clock)
        for unconfirmed in (False, 'true', 1, None):
            with self.assertRaisesRegex(Conflict,'late_move_fee_confirmation_required'):
                packages.decide_late_move(self.s,'teacher',r['id'],True,fee_received=unconfirmed,now=clock)
        self.assertEqual(self.s.mine('a')[0]['start'],int((self.slot+timedelta(days=2)).timestamp()))
        with self.s.connect() as db:
            self.assertEqual(packages.late_move_requests(db,'a')[0]['state'],'pending')
        self.assertEqual(packages.decide_late_move(self.s,'teacher',r['id'],True,fee_received=True,now=clock),'approved')
        self.assertEqual(packages.decide_late_move(self.s,'teacher',r['id'],True,now=clock),'approved')
        self.assertEqual(self.s.mine('a')[0]['start'],int(target.timestamp()));self.assertEqual(self.wallet()[0]['remaining'],9)
