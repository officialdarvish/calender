import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from masi.scheduling import Schedule, Conflict, TEHRAN, display, epoch

NOW=datetime(2030,1,1,tzinfo=timezone.utc)
def at(h,m=0):
    return datetime(2030,1,2,h,m,tzinfo=TEHRAN)

class TestSchedule(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'data.sqlite3'
        self.s=Schedule(self.path)
        self.s.set_window(at(10),at(12),True)
    def tearDown(self): self.tmp.cleanup()
    def book(self,start,duration,student='alice',token='1',**kw):
        return self.s.reserve(student,token,start,duration,now=NOW,**kw)
    def state(self,start,duration): return self.s.state(start,duration,now=NOW)
    def test_50_blocks_two(self):
        self.book(at(10),50)
        for duration in (25,50):
            self.assertEqual(self.state(at(10),duration),'reserved')
            self.assertEqual(self.state(at(10,30),duration),'reserved')
            self.assertEqual(self.state(at(11),duration),'free')
    def test_25_blocks_one(self):
        self.book(at(10),25)
        for d in (25,50):
            self.assertEqual(self.state(at(10),d),'reserved')
            self.assertEqual(self.state(at(10,30),d),'free')
    def test_later_25(self):
        self.book(at(10,30),25)
        self.assertEqual(self.state(at(10),25),'free')
        self.assertEqual(self.state(at(10),50),'reserved')
    def test_end_and_outside(self):
        self.assertEqual(self.state(at(11,30),25),'free')
        self.assertEqual(self.state(at(11,30),50),'short')
        self.assertEqual(self.state(at(12),25),'outside')
    def test_close_preserves_and_cancel_respects_closed(self):
        i=self.book(at(10),50)
        self.s.set_window(at(10,30),at(11),False)
        self.assertEqual(self.state(at(10,30),25),'reserved')
        self.assertEqual(self.s.mine('alice')[0]['cancelled'],0)
        self.s.cancel('alice',i,now=NOW)
        self.assertEqual(self.state(at(10),25),'free')
        self.assertEqual(self.state(at(10),50),'short')
        self.assertEqual(self.state(at(10,30),25),'outside')
    def test_move_atomic(self):
        i=self.book(at(10),50)
        self.book(at(11),25,'bob')
        with self.assertRaises(Conflict): self.book(at(11),50,token='move',move_id=i)
        self.assertEqual(self.state(at(10),25),'reserved')
        self.book(at(11,30),25,token='move',move_id=i)
        self.assertEqual(self.state(at(10),50),'free')
    def test_owner_isolation(self):
        i=self.book(at(10),25)
        self.assertEqual(self.s.mine('bob'),[])
        with self.assertRaises(PermissionError): self.s.cancel('bob',i,now=NOW)
        with self.assertRaises(PermissionError): self.book(at(11),25,'bob',move_id=i)
    def test_idempotency(self):
        i=self.book(at(10),25)
        self.assertEqual(self.book(at(10),25),i)
        with self.assertRaises(Conflict): self.book(at(11),25)
        self.assertEqual(len(self.s.mine('alice')),1)
    def test_concurrent_accounts(self):
        barrier=threading.Barrier(2)
        def attempt(student,start,duration):
            barrier.wait(timeout=5)
            try: return self.book(start,duration,student)
            except Conflict: return None
        with ThreadPoolExecutor(2) as pool:
            a=pool.submit(attempt,'alice',at(10),50)
            b=pool.submit(attempt,'bob',at(10,30),25)
            self.assertEqual(sum(f.result() is not None for f in (a,b)),1)
        self.assertEqual(len(self.s.mine('alice'))+len(self.s.mine('bob')),1)
    def test_database_trigger(self):
        self.book(at(10),50)
        with self.assertRaises(sqlite3.IntegrityError), sqlite3.connect(self.path) as db:
            db.execute('INSERT INTO bookings(student,start,duration) VALUES(?,?,?)',('bob',epoch(at(10,30)),25))
    def test_midnight_and_conversion(self):
        end=at(23,30)+timedelta(minutes=30)
        self.s.set_window(at(23),end,True)
        self.assertEqual(self.state(at(23),50),'free')
        self.assertEqual(self.state(at(23,30),50),'short')
        self.assertEqual(display(epoch(at(20)),'Asia/Shanghai').isoformat(),'2030-01-03T00:30:00+08:00')
        self.assertEqual(display(epoch(at(10)),'Asia/Kathmandu').strftime('%H:%M'),'12:15')
    def test_invalid_grid_and_duration(self):
        with self.assertRaises(ValueError): self.book(at(10,25),25)
        with self.assertRaises(ValueError): self.book(at(10),30)
    def test_past_and_repeated_cancel(self):
        i=self.book(at(10),25)
        self.s.cancel('alice',i,now=NOW)
        self.s.cancel('alice',i,now=NOW)
        with self.assertRaises(Conflict): self.s.reserve('bob','x',at(10),25,now=at(11))

if __name__=='__main__': unittest.main()
