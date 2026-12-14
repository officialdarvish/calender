import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from datetime import datetime, timedelta, timezone
from masi.lifecycle import LifecycleSchedule
from masi.pricing import PriceChanged
from masi.scheduling import Conflict

class PricingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s=LifecycleSchedule(Path(self.tmp.name)/'test.sqlite3')
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.start=datetime(2026,1,2,6,30,tzinfo=timezone.utc)
        self.s.set_window(self.start,self.start+timedelta(hours=5),True)
    def prices(self,a='12.50',b='20',c='USD'):
        return self.s.set_prices({'25':{'amount':a,'currency':c},'50':{'amount':b,'currency':c}})
    def reserve(self,token,duration=50,revision=0,offset=0,move_id=0):
        return self.s.reserve('a',token,self.start+timedelta(minutes=offset),duration,now=self.now,price_revision=revision,move_id=move_id)
    def test_unset_and_legacy(self):
        self.assertIsNone(self.s.prices()['25']['amount'])
        pk=self.reserve('old')
        self.prices()
        self.assertIsNone(self.s.mine('a')[0]['price']['amount'])
        self.reserve('move',offset=60,move_id=pk)
        self.assertIsNone(self.s.mine('a')[0]['price']['amount'])
    def test_stale_price_and_retry(self):
        p=self.prices()
        self.assertEqual(p['25']['amount'],'12.5')
        self.assertEqual(p['50']['amount'],'20')
        with self.assertRaises(PriceChanged) as e:
            self.reserve('stale')
        self.assertEqual(e.exception.quote['amount'],'20')
        self.assertEqual(self.s.mine('a'),[])
        pk=self.reserve('stale',revision=p['50']['revision'])
        self.prices(b='22',c='USD')
        self.assertEqual(self.reserve('stale',revision=p['50']['revision']),pk)
        self.assertEqual(self.s.mine('a')[0]['price']['currency'],'USD')
        self.assertEqual(self.s.mine('a')[0]['price']['amount'],'20')
        self.reserve('move',offset=60,move_id=pk)
        self.assertEqual(self.s.mine('a')[0]['price']['amount'],'20')
        self.reserve('new',revision=2,offset=120)
        self.assertEqual(self.s.mine('a')[1]['price']['currency'],'USD')
    def test_changed_duration_requires_quote(self):
        p=self.prices()
        pk=self.reserve('old',revision=p['50']['revision'])
        with self.assertRaises(PriceChanged):
            self.reserve('move',duration=25,offset=60,move_id=pk)
        self.reserve('move',duration=25,revision=p['25']['revision'],offset=60,move_id=pk)
        self.assertEqual(self.s.mine('a')[0]['price']['amount'],'12.5')
    def test_invalid_is_atomic_and_clear_has_revision(self):
        p=self.prices()
        with self.assertRaises(ValueError):
            self.prices(a='13',b='0')
        self.assertEqual(self.s.prices(),p)
        self.assertEqual(self.prices(),p)
        cleared=self.s.set_prices({'25':{'amount':None,'currency':None},'50':{'amount':None,'currency':None}})
        self.assertIsNone(cleared['50']['amount'])
        with self.assertRaises(PriceChanged):
            self.reserve('old',revision=p['50']['revision'])
        self.reserve('new',revision=cleared['50']['revision'])
        self.assertIsNone(self.s.mine('a')[0]['price']['amount'])

    def test_legacy_currency_requires_explicit_usd_replacement(self):
        # Seed the old schema exactly as an upgraded database would contain it.
        with self.s.write() as db:
            db.execute("INSERT INTO lesson_prices VALUES(50,'20.123456','EUR',7)")
            pk=db.execute("INSERT INTO bookings(student,start,duration) VALUES(?,?,?)",
                ('a',int(self.start.timestamp()),50)).lastrowid
            db.execute("INSERT INTO booking_prices VALUES(?,?,?,?)",(pk,'20.123456','EUR',7))
        q=self.s.prices()['50']
        self.assertIsNone(q['amount'])
        self.assertTrue(q['legacy'])
        self.assertEqual(self.s.prices(teacher=True)['50']['legacy_price']['amount'],'20.123456')
        with self.assertRaises(Conflict):
            self.reserve('legacy-new',revision=7,offset=120)
        with self.assertRaises(ValueError):
            self.prices(c='EUR')
        with self.assertRaises(ValueError):
            self.prices(b='12.345')
        self.s.set_prices({'25':{'amount':'10'},'50':{'amount':None}})
        self.assertTrue(self.s.prices()['50']['legacy'])
        self.s.set_prices({'25':{'amount':'10'},'50':{'amount':'20.01'}})
        self.assertEqual(self.s.prices()['50'],{'amount':'20.01','currency':'USD','revision':8})
        self.assertEqual(self.s.mine('a')[0]['price']['currency'],'EUR')
        self.assertEqual(self.s.mine('a')[0]['price']['amount'],'20.123456')
        with self.s.connect() as db:
            self.assertEqual(db.execute('SELECT amount FROM legacy_lesson_prices WHERE duration=50').fetchone()[0],'20.123456')
        self.reserve('usd-new',revision=8,offset=120)
        self.assertEqual(self.s.mine('a')[1]['price']['currency'],'USD')
