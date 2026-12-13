import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from datetime import datetime,timedelta,timezone
from masi.lifecycle import LifecycleSchedule
from masi.notifications import preview,claim,valid,finish,run

class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s=LifecycleSchedule(Path(self.tmp.name)/'db.sqlite3')
        self.start=datetime(2026,1,2,6,30,tzinfo=timezone.utc)
        self.now=self.start-timedelta(hours=1)
        self.s.set_window(self.start,self.start+timedelta(hours=3),True)
        self.pk=self.s.reserve('a','book',self.start,50,now=self.now,student_zone='Asia/Shanghai',language='zh')
    def test_reminder_and_uncertain_no_duplicate(self):
        self.assertEqual(preview(self.s,'reminder',now=self.now),0)
        due=self.start-timedelta(minutes=30)
        self.assertEqual(preview(self.s,'reminder',now=due),1)
        job=claim(self.s,'reminder',now=due)
        self.assertEqual(job['zone'],'Asia/Shanghai')
        self.assertIsNone(claim(self.s,'reminder',now=due))
        finish(self.s,job['id'],'uncertain',now=due)
        self.assertIsNone(claim(self.s,'reminder',now=due))
    def test_move_invalidates_claim(self):
        job=claim(self.s,'telegram',now=self.now)
        self.assertTrue(valid(self.s,job,now=self.now))
        self.s.reserve('a','move',self.start+timedelta(hours=1),50,now=self.now,move_id=self.pk)
        self.assertFalse(valid(self.s,job,now=self.now))
        finish(self.s,job['id'],'skipped',now=self.now)
        new=claim(self.s,'telegram',now=self.now)
        self.assertNotEqual(job['id'],new['id'])
        self.s.cancel('a',self.pk,now=self.now)
        self.assertFalse(valid(self.s,new,now=self.now))
    def test_dry_run_never_claims(self):
        self.assertEqual(run(self.s,'telegram')['mode'],'dry-run')
        self.assertIsNotNone(claim(self.s,'telegram',now=self.now))
