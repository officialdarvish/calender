import sqlite3
import tempfile
import unittest
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone
from pathlib import Path

from masi.scheduling import Conflict, SCHEMA, TEHRAN, epoch
from masi.lifecycle import LifecycleSchedule, DDL as LIFECYCLE_DDL
from masi import packages


class TrialDurationTests(unittest.TestCase):
    def test_existing_database_migration_and_new_booking(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'legacy.sqlite3'
            old_schema = SCHEMA.replace('CHECK(duration IN (20,25,50))','CHECK(duration IN (25,50))')
            now = datetime(2030, 7, 1, tzinfo=timezone.utc)
            start = datetime(2030, 7, 2, 10, tzinfo=TEHRAN)
            with sqlite3.connect(path) as db:
                db.executescript(old_schema + packages.DDL)
                db.executescript(LIFECYCLE_DDL)
                db.execute('INSERT INTO bookings VALUES(41,?,?,50,1)', ('old-paid', epoch(start)))
                db.execute('INSERT INTO bookings VALUES(42,?,?,25,0)', ('legacy', epoch(start)))
                db.execute("INSERT INTO trial_bookings VALUES('legacy',42,'{}')")
                db.execute('CREATE TABLE legacy_child(b INTEGER REFERENCES bookings(id))')
                db.execute('INSERT INTO legacy_child VALUES(42)')
            schedule = LifecycleSchedule(path)
            schedule = LifecycleSchedule(path)  # second initialization is safe
            schedule.set_window(start, start + timedelta(hours=2), True)
            with schedule.connect() as db:
                self.assertEqual(db.execute('SELECT * FROM bookings WHERE id=42').fetchone()['duration'], 25)
                self.assertEqual(db.execute('SELECT booking_id FROM trial_bookings WHERE student=?', ('legacy',)).fetchone()[0], 42)
                self.assertEqual(db.execute('SELECT duration FROM bookings WHERE id=41').fetchone()[0], 50)
                self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
                self.assertEqual(db.execute('SELECT b FROM legacy_child').fetchone()[0], 42)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM sqlite_master WHERE tbl_name='bookings' AND type='trigger'").fetchone()[0], 4)
                answers = {q['id']: q['options'][0] if q['options'] else 'Speaking'
                           for q in packages.questions(db, 'en')}
            trial = start + timedelta(minutes=30)
            pk = packages.trial(schedule, 'new', trial, 'America/New_York', 'en', answers, now=now)
            self.assertEqual(schedule.mine('new')[0]['duration'], 20)
            self.assertEqual(datetime.fromtimestamp(epoch(trial),timezone.utc).astimezone(
                ZoneInfo('America/New_York')).utcoffset(), timedelta(hours=-4))
            self.assertEqual(schedule.state(trial, 25, now=now), 'reserved')
            self.assertEqual(schedule.state(trial + timedelta(minutes=30), 25, now=now), 'free')
            with self.assertRaisesRegex(Conflict, 'trial_ineligible'):
                packages.trial(schedule,'new',trial+timedelta(minutes=30),'UTC','en',answers,now=now)
            with self.assertRaises(ValueError):
                schedule.reserve('paid','paid',trial+timedelta(minutes=30),20,now=now)
            with schedule.connect() as db:
                jobs = {(r['booking_id'],r['kind']):r['due'] for r in db.execute('SELECT * FROM jobs')}
            self.assertEqual(jobs[(42,'attendance')], epoch(start)+25*60+600)
            self.assertEqual(jobs[(pk,'attendance')], epoch(trial)+20*60+600)
            self.assertEqual(jobs[(pk,'reminder')], epoch(trial)-1800)
            for student, booking, changed in [('new',pk,25),('legacy',42,20),('legacy',42,50)]:
                with self.assertRaisesRegex(Conflict,'order_duration_immutable'):
                    schedule.reserve(student,'bad-move',trial+timedelta(minutes=30),changed,move_id=booking,now=now)
            schedule.reserve('legacy','good-move',trial+timedelta(minutes=30),25,move_id=42,now=now)
            self.assertEqual(schedule.mine('legacy')[0]['duration'],25)
            self.assertGreater(pk,42)
