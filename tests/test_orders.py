import unittest
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from pathlib import Path
from datetime import datetime,timedelta
from masi.scheduling import TEHRAN,Conflict
from masi.lifecycle import LifecycleSchedule
from masi import orders

class OrderTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=LifecycleSchedule(Path(self.tmp.name)/'db')
        self.now=datetime(2030,1,1,12,tzinfo=TEHRAN)
        self.a=self.now+timedelta(days=1)
        self.b=self.a+timedelta(days=2)
        for t in (self.a,self.b):
            self.s.set_window(t,t+timedelta(hours=3),True)
        self.s.set_prices({'25':{'amount':'10','currency':'USD'},'50':{'amount':'18','currency':'USD'}})
    def item(self,t,d=25,rev=1):
        return {'start':t.isoformat(),'duration':d,'price_revision':rev}
    def create(self,who='a',token='x',items=None,now=None):
        return orders.create(self.s,who,token,items or [self.item(self.a,50),self.item(self.b)],'Asia/Shanghai','zh',now=now or self.now)
    def pay(self,o,**kw):
        return orders.settle_verified(self.s,o['id'],'fixture',kw.pop('event','e'),kw.pop('ref','tx'),kw.pop('amount','28'),'USD',now=kw.pop('now',self.now),**kw)
    def test_atomic_conflict_and_no_notifications(self):
        self.s.reserve('b','old',self.b,25,now=self.now,price_revision=1)
        with self.assertRaises(orders.SelectionConflict) as e:
            self.create()
        self.assertEqual(e.exception.index,1)
        self.assertEqual(self.s.state(self.a,50,now=self.now),'free')
        self.assertEqual(self.s.mine('a'),[])
    def test_duplicate_and_concurrent_hold(self):
        def attempt(who):
            try:return self.create(who)
            except Conflict:return None
        with ThreadPoolExecutor(2) as pool:
            result=list(pool.map(attempt,['a','b']))
        self.assertEqual(sum(r is not None for r in result),1)
        who='a' if result[0] else 'b'
        o=result[0] or result[1]
        self.assertEqual(self.create(who)['id'],o['id'])
        self.assertEqual(self.s.state(self.a+timedelta(minutes=30),25,now=self.now),'reserved')
        self.assertEqual(self.s.due(now=self.now),[])
    def test_exact_payment_and_duplicate_event(self):
        o=self.create()
        self.assertEqual(o['total'],'28')
        paid=self.pay(o)
        self.assertEqual(paid['state'],'confirmed')
        self.assertEqual(self.pay(o)['state'],'confirmed')
        self.assertEqual(self.pay(o,event='e2')['state'],'confirmed')
        self.assertEqual(len(self.s.mine('a')),2)
        self.assertEqual(len(self.s.due(now=self.now)),2)
    def test_four_nonoverlapping_lessons_on_one_day_paid_as_one_order(self):
        starts = [self.a + timedelta(minutes=n) for n in (0, 30, 60, 90)]
        self.s.set_window(self.now, self.now + timedelta(hours=2), True)
        with self.assertRaises(orders.SelectionConflict):
            self.create(token='same-day', items=[self.item(self.now + timedelta(minutes=30))])
        order = self.create(items=[self.item(t, d) for t, d in zip(starts, (25, 25, 25, 50))])
        self.assertEqual(order['total'], '48')
        self.assertEqual(len(order['lessons']), 4)
        self.assertEqual(self.s.mine('a'), [])
        self.assertEqual(self.pay(order, amount='48')['state'], 'confirmed')
        self.assertEqual(self.pay(order, amount='48')['state'], 'confirmed')
        self.assertEqual(len(self.s.mine('a')), 4)

    def test_expired_late_partial_and_failed(self):
        o=self.create()
        late=self.now+timedelta(minutes=15)
        self.assertEqual(orders.get(self.s,'a',o['id'],now=late)['state'],'expired')
        self.assertEqual(self.s.state(self.a,25,now=late),'free')
        self.assertEqual(self.pay(o,now=late)['payment_state'],'review')
        self.assertEqual(self.s.mine('a'),[])
        o2=self.create(token='second',now=late)
        self.assertEqual(self.pay(o2,event='partial',ref='partial',amount='27',now=late)['payment_state'],'review')
        self.assertEqual(self.s.state(self.a,25,now=late),'free')
        o3=self.create(token='third',now=late)
        self.assertEqual(self.pay(o3,event='failed',ref='failed',success=False,now=late)['state'],'cancelled')
        self.assertEqual(self.s.mine('a'),[])
    def test_prices_and_overlap(self):
        with self.assertRaises(orders.SelectionConflict):
            self.create(items=[self.item(self.a,50),self.item(self.a+timedelta(minutes=30))])
        with self.assertRaises(orders.SelectionConflict):
            self.create(items=[self.item(self.a,rev=0)])
        with self.assertRaises(ValueError):
            self.s.set_prices({'25':{'amount':'10','currency':'USD'},'50':{'amount':'18','currency':'EUR'}})
        with self.s.write() as db:
            db.execute("UPDATE lesson_prices SET currency='EUR' WHERE duration=50")
        with self.assertRaises(orders.SelectionConflict) as e:
            self.create(items=[self.item(self.a,50)])
        self.assertEqual(str(e.exception),'price_unannounced')
        self.s.set_prices({'25':{'amount':None,'currency':None},'50':{'amount':'18','currency':'USD'}})
        with self.assertRaises(orders.SelectionConflict) as e:
            self.create(items=[self.item(self.b,rev=2)])
        self.assertEqual(str(e.exception),'price_unannounced')

    def test_verified_nonfinal_and_repeated_late_success(self):
        o=self.create()
        result=self.pay(o,force_review=True)
        self.assertEqual(result['payment_state'],'review')
        self.assertEqual(result['state'],'cancelled')
        self.assertEqual(self.s.mine('a'),[])
        o2=self.create(token='again')
        self.pay(o2,event='fail',ref='same-ref',success=False)
        self.assertEqual(self.pay(o2,event='late',ref='same-ref')['payment_state'],'review')
        self.assertEqual(self.s.mine('a'),[])
