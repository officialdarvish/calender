"""Durable local event queue; transport workers are deliberately not implemented."""
from .scheduling import Schedule, Conflict

DDL = '''
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS booking_revisions(
 booking_id INTEGER PRIMARY KEY, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
 id INTEGER PRIMARY KEY, booking_id INTEGER NOT NULL, revision INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('reminder','attendance','telegram')),
 due INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending'
 CHECK(state IN ('pending','void','done')), UNIQUE(booking_id,revision,kind));
CREATE INDEX IF NOT EXISTS jobs_due ON jobs(state,due);
CREATE TABLE IF NOT EXISTS attendance(
 booking_id INTEGER NOT NULL, revision INTEGER NOT NULL,
 answer TEXT NOT NULL CHECK(answer IN ('held','notheld')),
 answered_at INTEGER NOT NULL, PRIMARY KEY(booking_id,revision));
CREATE TRIGGER IF NOT EXISTS lifecycle_insert AFTER INSERT ON bookings
WHEN NEW.cancelled=0 BEGIN
 INSERT INTO booking_revisions VALUES(NEW.id,1);
 INSERT INTO jobs(booking_id,revision,kind,due) VALUES
 (NEW.id,1,'reminder',NEW.start-1800),
 (NEW.id,1,'attendance',NEW.start+NEW.duration*60+600),
 (NEW.id,1,'telegram',0);
END;
CREATE TRIGGER IF NOT EXISTS lifecycle_change AFTER UPDATE OF start,duration,cancelled ON bookings
WHEN OLD.start<>NEW.start OR OLD.duration<>NEW.duration OR OLD.cancelled<>NEW.cancelled
BEGIN
 UPDATE jobs SET state='void' WHERE booking_id=NEW.id AND state='pending';
 UPDATE booking_revisions SET revision=revision+1 WHERE booking_id=NEW.id;
 INSERT INTO jobs(booking_id,revision,kind,due)
 SELECT NEW.id,revision,'reminder',NEW.start-1800 FROM booking_revisions
 WHERE booking_id=NEW.id AND NEW.cancelled=0;
 INSERT INTO jobs(booking_id,revision,kind,due)
 SELECT NEW.id,revision,'attendance',NEW.start+NEW.duration*60+600 FROM booking_revisions
 WHERE booking_id=NEW.id AND NEW.cancelled=0;
 INSERT INTO jobs(booking_id,revision,kind,due)
 SELECT NEW.id,revision,'telegram',0 FROM booking_revisions
 WHERE booking_id=NEW.id AND NEW.cancelled=0;
END;
-- Existing rows are supported when upgrading from the initial scheduling core.
INSERT OR IGNORE INTO booking_revisions SELECT id,1 FROM bookings;
INSERT OR IGNORE INTO jobs(booking_id,revision,kind,due)
 SELECT b.id,r.revision,'reminder',b.start-1800 FROM bookings b
 JOIN booking_revisions r ON r.booking_id=b.id WHERE b.cancelled=0;
INSERT OR IGNORE INTO jobs(booking_id,revision,kind,due)
 SELECT b.id,r.revision,'attendance',b.start+b.duration*60+600 FROM bookings b
 JOIN booking_revisions r ON r.booking_id=b.id WHERE b.cancelled=0;
-- No historical Telegram alerts on migration.
COMMIT;
'''

class LifecycleSchedule(Schedule):
    def __init__(self,path):
        super().__init__(path)
        with self.connect() as db:
            db.executescript(DDL)

    def due(self, *, now=None):
        """Internal worker input only; does not send or mark jobs delivered."""
        clock=self._now(now)
        with self.connect() as db:
            return [dict(row) for row in db.execute('''
                SELECT j.*,b.student FROM jobs j JOIN bookings b ON b.id=j.booking_id
                JOIN booking_revisions r ON r.booking_id=b.id AND r.revision=j.revision
                WHERE j.state='pending' AND b.cancelled=0 AND j.due<=?
                AND (j.kind<>'reminder' OR b.start>?) ORDER BY j.due,j.id
                ''',(clock,clock))]

    def answer(self, student, booking_id, answer, *, now=None):
        if answer not in ('held','notheld'):
            raise ValueError('invalid attendance answer')
        with self.write() as db:
            b=db.execute('''SELECT b.*,r.revision FROM bookings b JOIN booking_revisions r
                ON b.id=r.booking_id WHERE b.id=? AND b.student=? AND b.cancelled=0
                ''',(booking_id,student)).fetchone()
            if not b:
                raise PermissionError('booking unavailable')
            clock=self._now(now)
            if clock < b['start']+b['duration']*60+600:
                raise Conflict('attendance question not due')
            prior=db.execute('SELECT answer FROM attendance WHERE booking_id=? AND revision=?',
                             (booking_id,b['revision'])).fetchone()
            if prior:
                if prior['answer']!=answer:
                    raise Conflict('attendance already answered')
                return prior['answer']
            db.execute('INSERT INTO attendance VALUES(?,?,?,?)',
                       (booking_id,b['revision'],answer,int(clock)))
            db.execute("UPDATE jobs SET state='done' WHERE booking_id=? AND revision=? AND kind='attendance'",
                       (booking_id,b['revision']))
            return answer

    def attendance_for(self,student,booking_id,*,now=None):
        with self.connect() as db:
            b=db.execute('''SELECT b.*,a.answer FROM bookings b JOIN booking_revisions r
               ON r.booking_id=b.id LEFT JOIN attendance a ON a.booking_id=b.id AND a.revision=r.revision
               WHERE b.id=? AND b.student=?''',(booking_id,student)).fetchone()
            if not b:
                raise PermissionError('booking unavailable')
            if b['cancelled']:
                return 'cancelled'
            if b['answer']:
                return b['answer']
            return 'pending' if self._now(now)>=b['start']+b['duration']*60+600 else 'confirmed'
