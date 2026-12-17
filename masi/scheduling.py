"""Transactional booking core; no HTTP/authentication layer yet."""
import sqlite3
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TEHRAN = ZoneInfo('Asia/Tehran')
UTC = timezone.utc
TRIAL_DURATION = 20

SCHEMA = '''
CREATE TABLE IF NOT EXISTS availability(start INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS bookings(
 id INTEGER PRIMARY KEY, student TEXT NOT NULL, start INTEGER NOT NULL,
 duration INTEGER NOT NULL CHECK(duration IN (20,25,50)),
 cancelled INTEGER NOT NULL DEFAULT 0 CHECK(cancelled IN (0,1)));
CREATE INDEX IF NOT EXISTS active_slots ON bookings(start) WHERE cancelled=0;
CREATE TABLE IF NOT EXISTS requests(
 student TEXT NOT NULL, token TEXT NOT NULL, operation TEXT NOT NULL,
 start INTEGER NOT NULL, duration INTEGER NOT NULL, target INTEGER NOT NULL,
 booking_id INTEGER NOT NULL, PRIMARY KEY(student,token));
CREATE TRIGGER IF NOT EXISTS prevent_overlap_insert BEFORE INSERT ON bookings
WHEN NEW.cancelled=0 AND EXISTS(SELECT 1 FROM bookings b WHERE b.cancelled=0
 AND b.start<NEW.start+NEW.duration*60 AND NEW.start<b.start+b.duration*60)
BEGIN SELECT RAISE(ABORT,'overlap'); END;
CREATE TRIGGER IF NOT EXISTS prevent_overlap_update BEFORE UPDATE ON bookings
WHEN NEW.cancelled=0 AND EXISTS(SELECT 1 FROM bookings b WHERE b.cancelled=0
 AND b.id<>OLD.id AND b.start<NEW.start+NEW.duration*60 AND NEW.start<b.start+b.duration*60)
BEGIN SELECT RAISE(ABORT,'overlap'); END;
'''

class Conflict(ValueError):
    pass

class WindowConflict(Conflict):
    def __init__(self, conflicts):
        super().__init__('window_conflict')
        self.conflicts=conflicts


def epoch(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('timezone-aware datetime required')
    local = value.astimezone(TEHRAN)
    if local.minute not in (0,30) or local.second or local.microsecond:
        raise ValueError('teacher half-hour grid required')
    return int(value.timestamp())


def display(start, zone):
    return datetime.fromtimestamp(start, UTC).astimezone(ZoneInfo(zone))


class Schedule:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            from .pricing import DDL
            from .extras import DDL as EXTRAS_DDL
            from .orders import DDL as ORDERS_DDL
            from .admin_events import DDL as ADMIN_DDL
            from .crypto_store import DDL as CRYPTO_DDL
            from .packages import DDL as PACKAGE_DDL
            db.executescript(SCHEMA+DDL+EXTRAS_DDL+ORDERS_DDL+ADMIN_DDL+CRYPTO_DDL+PACKAGE_DDL)
            self._migrate_trial_duration(db)

    @staticmethod
    def _migrate_trial_duration(db):
        # SQLite table replacement (not renaming the original): incoming FK
        # references keep pointing at bookings and all original IDs survive.
        legacy = 'CHECK(duration IN (25,50))'
        migrated = 'CHECK(duration IN (20,25,50))'

        def schema():
            return db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='bookings'").fetchone()[0]

        observed = schema()
        if migrated in observed:
            return
        if legacy not in observed:
            raise RuntimeError("unrecognized bookings duration schema")
        foreign_keys = db.execute("PRAGMA foreign_keys").fetchone()[0]
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("BEGIN IMMEDIATE")
        try:
            sql = schema()
            if migrated not in sql:
                if legacy not in sql or [r[1] for r in db.execute("PRAGMA table_xinfo(bookings)")] != [
                        "id", "student", "start", "duration", "cancelled"]:
                    raise RuntimeError("unrecognized bookings schema")
                dependents = [r[0] for r in db.execute(
                    "SELECT sql FROM sqlite_master WHERE tbl_name='bookings' AND type IN ('index','trigger') AND sql IS NOT NULL")]
                new_sql = sql.replace("CREATE TABLE bookings", "CREATE TABLE bookings_trial_migration", 1)
                if new_sql == sql:
                    raise RuntimeError("unrecognized bookings schema")
                db.execute(new_sql.replace(legacy, migrated))
                db.execute("INSERT INTO bookings_trial_migration(id,student,start,duration,cancelled) "
                           "SELECT id,student,start,duration,cancelled FROM bookings")
                db.execute("DROP TABLE bookings")
                db.execute("ALTER TABLE bookings_trial_migration RENAME TO bookings")
                for ddl in dependents:
                    db.execute(ddl)
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise RuntimeError("booking migration would leave invalid foreign keys")
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.execute(f"PRAGMA foreign_keys={foreign_keys}")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def write(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def set_window(self, begin, end, opened):
        a, b = epoch(begin), epoch(end)
        if b <= a or b-a > 86400:
            raise ValueError('invalid window')
        with self.write() as db:
            sql = ('INSERT OR IGNORE INTO availability VALUES(?)' if opened else
                   'DELETE FROM availability WHERE start=?')
            db.executemany(sql, [(t,) for t in range(a,b,1800)])

    @staticmethod
    def teacher_cell_state(db, start, now):
        """Availability of the half-hour cell, not a 25/50-minute lesson."""
        if start <= now:
            return 'past'
        if db.execute("""SELECT 1 FROM bookings WHERE cancelled=0
            AND start<? AND start+duration*60>? LIMIT 1""",(start+1800,start)).fetchone():
            return 'reserved'
        from .orders import occupied
        if occupied(db,start,30,now):
            return 'reserved'
        return 'open' if db.execute('SELECT 1 FROM availability WHERE start=?',(start,)).fetchone() else 'closed'

    def set_teacher_window(self, begin, end, opened, *, now=None):
        """Guard the entire requested window under the same write lock as bookings.
        Explicit desired state is safe to retry; never cancel or modify bookings."""
        a,b=epoch(begin),epoch(end)
        if type(opened) is not bool or not 0<b-a<=86400 or (b-a)%1800:
            raise ValueError('invalid window')
        with self.write() as db:
            clock=self._now(now)
            cells=list(range(a,b,1800))
            for cell in cells:
                state=self.teacher_cell_state(db,cell,clock)
                if state in ('past','reserved'):
                    raise Conflict(state)
            sql=('INSERT OR IGNORE INTO availability VALUES(?)' if opened else
                 'DELETE FROM availability WHERE start=?')
            db.executemany(sql,[(cell,) for cell in cells])
            return self.teacher_cell_state(db,a,clock)

    def save_teacher_cells(self, day, changes, *, now=None):
        """Compare every cell and commit all or none under the booking write lock."""
        if not isinstance(changes,list) or not 1<=len(changes)<=48:
            raise ValueError('invalid changes')
        parsed={}
        for item in changes:
            if not isinstance(item,dict) or set(item)!={'index','expected','opened'}:
                raise ValueError('invalid cell')
            i=item['index']
            if type(i) is not int or not 0<=i<48 or i in parsed or item['expected'] not in ('open','closed') or type(item['opened']) is not bool or item['opened']==(item['expected']=='open'):
                raise ValueError('invalid cell')
            parsed[i]=item
        base=epoch(datetime.combine(day,datetime.min.time(),TEHRAN))
        with self.write() as db:
            clock=self._now(now)
            conflicts=[]
            for i,item in parsed.items():
                state=self.teacher_cell_state(db,base+i*1800,clock)
                if state!=item['expected']:
                    conflicts.append({'index':i,'state':state})
            if conflicts:
                raise WindowConflict(conflicts)
            for i,item in parsed.items():
                sql='INSERT OR IGNORE INTO availability VALUES(?)' if item['opened'] else 'DELETE FROM availability WHERE start=?'
                db.execute(sql,(base+i*1800,))
            return [{'index':i,'state':self.teacher_cell_state(db,base+i*1800,clock)} for i in parsed]

    @staticmethod
    def lead_state(start,now):
        mode=os.environ.get('MASI_BOOKING_LEAD','tomorrow')
        if mode not in ('tomorrow','24h'):
            raise ValueError('invalid booking lead policy')
        if start<now:
            return 'past'
        if datetime.fromtimestamp(start,TEHRAN).date()<=datetime.fromtimestamp(now,TEHRAN).date():
            return 'lead'
        if mode=='24h' and start<now+86400:
            return 'lead'
        return None

    @staticmethod
    def _state(db, start, duration, now, ignore=0):
        if duration not in (TRIAL_DURATION,25,50):
            raise ValueError('invalid duration')
        if start < now:
            return 'past'
        if db.execute('''SELECT 1 FROM bookings WHERE cancelled=0 AND id<>?
            AND start<? AND start+duration*60>?''', (ignore,start+duration*60,start)).fetchone():
            return 'reserved'
        from .orders import occupied
        if occupied(db,start,duration,now):
            return 'reserved'
        if not db.execute('SELECT 1 FROM availability WHERE start=?',(start,)).fetchone():
            return 'outside'
        lead=Schedule.lead_state(start,now)
        if lead:
            return lead
        for t in range(start,start+duration*60,1800):
            if not db.execute('SELECT 1 FROM availability WHERE start=?',(t,)).fetchone():
                return 'short'
        return 'free'

    def state(self, begin, duration, *, now=None):
        with self.connect() as db:
            db.execute('BEGIN')
            return self._state(db,epoch(begin),duration,self._now(now))

    @staticmethod
    def _now(now):
        if now is None:
            return datetime.now(UTC).timestamp()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError('timezone-aware clock required')
        return now.timestamp()

    def prices(self, *, teacher=False):
        from .pricing import quote, teacher_quote
        read=teacher_quote if teacher else quote
        with self.connect() as db:
            db.execute('BEGIN')
            return {str(d):read(db,d) for d in (25,50)}

    def set_prices(self, values):
        from .pricing import set_prices
        with self.write() as db:
            return set_prices(db,values)

    def reserve(self, student, token, begin, duration, *, move_id=0, now=None, price_revision=0, student_zone=None, language=None):
        from .pricing import quote, snapshot, PriceChanged
        from .extras import validate_context, save_context
        if (student_zone is None)!=(language is None):
            raise ValueError('incomplete booking preferences')
        if student_zone is not None:
            validate_context(student_zone,language)
        if type(price_revision) is not int or price_revision < 0:
            raise ValueError('invalid price revision')
        if not student or not token or len(token)>128 or (duration not in (25,50) and not (move_id and duration==TRIAL_DURATION)):
            raise ValueError('invalid request')
        start = epoch(begin)
        op = 'move' if move_id else 'book'
        with self.write() as db:
            old = db.execute('SELECT * FROM requests WHERE student=? AND token=?',(student,token)).fetchone()
            if old:
                if (old['operation'],old['start'],old['duration'],old['target']) != (op,start,duration,move_id):
                    raise Conflict('idempotency key reused')
                return old['booking_id']
            clock = self._now(now)
            if move_id:
                row = db.execute('SELECT * FROM bookings WHERE id=? AND student=? AND cancelled=0',(move_id,student)).fetchone()
                if not row:
                    raise PermissionError('booking unavailable')
                trial = db.execute("SELECT 1 FROM trial_bookings WHERE booking_id=?",(move_id,)).fetchone()
                if (trial and duration!=row['duration']) or (duration==TRIAL_DURATION and not trial):
                    raise Conflict('order_duration_immutable')
                if row['start'] <= clock:
                    raise Conflict('class already started')
            preserve = bool(move_id and row['duration']==duration)
            if not preserve:
                current=quote(db,duration)
                if price_revision!=current['revision']:
                    raise PriceChanged(current)
                if current.get('legacy'):
                    raise Conflict('price_unannounced')
            status = self._state(db,start,duration,clock,move_id)
            if status != 'free':
                raise Conflict(status)
            if move_id:
                from .packages import check_move
                check_move(db,row,duration,start,clock)
                db.execute('UPDATE bookings SET start=?,duration=? WHERE id=?',(start,duration,move_id))
                booking_id = move_id
            else:
                booking_id = db.execute('INSERT INTO bookings(student,start,duration) VALUES(?,?,?)',(student,start,duration)).lastrowid
            if not preserve:
                snapshot(db,booking_id,current)
            if student_zone is not None:
                save_context(db,booking_id,student_zone,language)
            if not move_id:
                from .admin_events import booking
                booking(db,booking_id,student,start,duration,student_zone)
            db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?)',(student,token,op,start,duration,move_id,booking_id))
            return booking_id

    def cancel(self, student, booking_id, *, now=None, teacher=False):
        with self.write() as db:
            row = db.execute('SELECT * FROM bookings WHERE id=? AND (? OR student=?)',(booking_id,int(teacher),student)).fetchone()
            if not row:
                raise PermissionError('booking unavailable')
            if row['cancelled']:
                return
            if row['start'] <= self._now(now):
                raise Conflict('class already started')
            from .packages import cancellation as package_cancel
            package_cancel(db,row,self._now(now),teacher=teacher)
            db.execute('UPDATE bookings SET cancelled=1 WHERE id=?',(booking_id,))
            from .admin_events import cancellation
            cancellation(db,booking_id,row['student'],'teacher' if teacher else 'student',row['start'])

    def mine(self, student):
        with self.connect() as db:
            from .pricing import saved
            from .extras import metadata
            db.execute('BEGIN')
            rows=[dict(r) for r in db.execute('SELECT * FROM bookings WHERE student=? ORDER BY start',(student,))]
            for row in rows:
                row['price']=saved(db,row['id'])
                from .packages import link
                pkg=link(db,row['id'])
                row['package_id']=pkg['order_id'] if pkg else None
                row['trial']=bool(db.execute('SELECT 1 FROM trial_bookings WHERE booking_id=?',(row['id'],)).fetchone())
                row.update(metadata(db,row['id']))
                if row['cancelled']:
                    row['meeting_url']=None
            return rows
