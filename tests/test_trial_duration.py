import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from masi.scheduling import Conflict, Schedule, SCHEMA, TEHRAN, epoch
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
                db.execute('INSERT INTO bookings VALUES(42,?,?,25,0)', ('legacy', epoch(start)))
                db.execute("INSERT INTO trial_bookings VALUES('legacy',42,'{}')")
                db.execute('CREATE TABLE legacy_child(b INTEGER REFERENCES bookings(id))')
                db.execute('INSERT INTO legacy_child VALUES(42)')
            schedule = Schedule(path)
            schedule = Schedule(path)  # second initialization is safe
            schedule.set_window(start, start + timedelta(hours=2), True)
            with schedule.connect() as db:
                self.assertEqual(db.execute('SELECT * FROM bookings WHERE id=42').fetchone()['duration'], 25)
                self.assertEqual(db.execute('SELECT booking_id FROM trial_bookings WHERE student=?', ('legacy',)).fetchone()[0], 42)
                self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
                self.assertEqual(db.execute('SELECT b FROM legacy_child').fetchone()[0], 42)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM sqlite_master WHERE tbl_name='bookings' AND type='trigger'").fetchone()[0], 2)
                answers = {q['id']: q['options'][0] if q['options'] else 'Speaking'
                           for q in packages.questions(db, 'en')}
            trial = start + timedelta(minutes=30)
            pk = packages.trial(schedule, 'new', trial, 'America/New_York', 'en', answers, now=now)
            self.assertEqual(schedule.mine('new')[0]['duration'], 20)
            self.assertEqual(datetime.fromtimestamp(epoch(trial),timezone.utc).astimezone(
                __import__('zoneinfo').ZoneInfo('America/New_York')).utcoffset(), timedelta(hours=-4))
            self.assertEqual(schedule.state(trial, 25, now=now), 'reserved')
            self.assertEqual(schedule.state(trial + timedelta(minutes=30), 25, now=now), 'free')
            with self.assertRaisesRegex(Conflict, 'trial_ineligible'):
                packages.trial(schedule,'new',trial+timedelta(minutes=30),'UTC','en',answers,now=now)
            with self.assertRaises(ValueError):
                schedule.reserve('paid','paid',trial+timedelta(minutes=30),20,now=now)
            self.assertGreater(pk,42)
