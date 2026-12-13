import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from masi.scheduling import TEHRAN, Conflict
from masi.lifecycle import LifecycleSchedule

START=datetime(2030,1,2,10,0,tzinfo=TEHRAN)
class TestLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'data.sqlite3'
        self.s=LifecycleSchedule(self.path)
        self.s.set_window(START,START+timedelta(hours=3),True)
    def tearDown(self): self.tmp.cleanup()
    def reserve(self,minutes=60):
        return self.s.reserve('alice','booking',START,50,now=START-timedelta(days=1,minutes=minutes))
    def kinds(self,now): return [r['kind'] for r in self.s.due(now=now)]
    def test_reminder_due_and_late_booking(self):
        self.reserve(10)
        self.assertIn('reminder',self.kinds(START-timedelta(minutes=10)))
        self.assertNotIn('reminder',self.kinds(START))
        self.assertNotIn('attendance',self.kinds(START+timedelta(minutes=59)))
        self.assertIn('attendance',self.kinds(START+timedelta(minutes=60)))
    def test_jobs_survive_restart_and_idempotency(self):
        i=self.reserve()
        self.s=LifecycleSchedule(self.path)
        self.assertEqual(self.reserve(),i)
        self.assertEqual(self.kinds(START-timedelta(minutes=30)).count('reminder'),1)
        self.assertEqual(self.kinds(START-timedelta(minutes=30)).count('telegram'),1)
    def test_cancel_voids_all(self):
        i=self.reserve()
        self.s.cancel('alice',i,now=START-timedelta(minutes=15))
        self.assertEqual(self.kinds(START+timedelta(hours=2)),[])
        self.assertEqual(self.s.attendance_for('alice',i,now=START),'cancelled')
    def test_reschedule_replaces_jobs_atomically(self):
        i=self.reserve()
        self.s.reserve('alice','move',START+timedelta(hours=1),50,move_id=i,now=START-timedelta(days=1,minutes=15))
        self.assertNotIn('reminder',self.kinds(START-timedelta(minutes=15)))
        jobs=self.s.due(now=START+timedelta(minutes=30))
        self.assertEqual({j['revision'] for j in jobs},{2})
        self.assertEqual([j['kind'] for j in jobs].count('reminder'),1)
        self.assertNotIn('attendance',self.kinds(START+timedelta(minutes=60)))
    def test_attendance_persistent_owner_and_exact_due(self):
        i=self.reserve()
        due=START+timedelta(minutes=60)
        with self.assertRaises(Conflict): self.s.answer('alice',i,'held',now=due-timedelta(seconds=1))
        with self.assertRaises(PermissionError): self.s.answer('bob',i,'held',now=due)
        self.assertEqual(self.s.attendance_for('alice',i,now=due),'pending')
        self.assertEqual(self.s.answer('alice',i,'notheld',now=due),'notheld')
        self.assertEqual(self.s.answer('alice',i,'notheld',now=due),'notheld')
        with self.assertRaises(Conflict): self.s.answer('alice',i,'held',now=due)
        self.s=LifecycleSchedule(self.path)
        self.assertEqual(self.s.attendance_for('alice',i,now=due),'notheld')
        self.assertNotIn('attendance',self.kinds(due))

if __name__=='__main__': unittest.main()
