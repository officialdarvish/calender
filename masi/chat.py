"""One student / teacher conversation; transactional close and separate mail outboxes."""
from datetime import datetime, timezone

TOPICS=('general','schedule','lesson','homework','next_step')
DDL="""
CREATE TABLE IF NOT EXISTS chat_messages(
 id INTEGER PRIMARY KEY, student TEXT NOT NULL, sender TEXT NOT NULL CHECK(sender IN ('student','teacher')),
 token TEXT NOT NULL, body TEXT NOT NULL, topic TEXT NOT NULL, stamp INTEGER NOT NULL,
 UNIQUE(student,sender,token));
CREATE INDEX IF NOT EXISTS chat_thread ON chat_messages(student,id);
CREATE TABLE IF NOT EXISTS chat_read(
 student TEXT NOT NULL, role TEXT NOT NULL, through_id INTEGER NOT NULL,
 PRIMARY KEY(student,role));
CREATE TABLE IF NOT EXISTS chat_batches(
 id INTEGER PRIMARY KEY, student TEXT NOT NULL, first_id INTEGER NOT NULL,
 last_id INTEGER NOT NULL, stamp INTEGER NOT NULL,
 UNIQUE(student,last_id));
CREATE TABLE IF NOT EXISTS chat_mail(
 batch_id INTEGER NOT NULL REFERENCES chat_batches(id), recipient TEXT NOT NULL
 CHECK(recipient IN ('student','teacher')), state TEXT NOT NULL DEFAULT 'pending'
 CHECK(state IN ('pending','claimed','sent','uncertain','skipped')),
 PRIMARY KEY(batch_id,recipient));
"""
def initialize(s):
    with s.connect() as db:
        db.executescript(DDL)

def clock():
    return int(datetime.now(timezone.utc).timestamp())

def send(s,student,role,token,body,topic):
    if role not in ('student','teacher') or not isinstance(token,str) or not 1<=len(token)<=128:
        raise ValueError('invalid message')
    if not isinstance(body,str) or not body.strip() or len(body)>4000 or topic not in TOPICS:
        raise ValueError('invalid message')
    body=body.strip()
    initialize(s)
    with s.write() as db:
        old=db.execute('SELECT * FROM chat_messages WHERE student=? AND sender=? AND token=?',(student,role,token)).fetchone()
        if old:
            if old['body']!=body or old['topic']!=topic:
                raise ValueError('message token reused')
            return old['id']
        return db.execute('INSERT INTO chat_messages(student,sender,token,body,topic,stamp) VALUES(?,?,?,?,?,?)',
                          (student,role,token,body,topic,clock())).lastrowid

def history(s,student,role,before=None):
    if role not in ('student','teacher'):
        raise ValueError('invalid role')
    initialize(s)
    with s.connect() as db:
        db.execute('BEGIN')
        cursor=db.execute('SELECT through_id FROM chat_read WHERE student=? AND role=?',(student,role)).fetchone()
        through=cursor['through_id'] if cursor else 0
        unread=db.execute('SELECT COUNT(*) FROM chat_messages WHERE student=? AND sender<>? AND id>?',(student,role,through)).fetchone()[0]
        rows=[dict(r) for r in db.execute("""SELECT id,sender,body,topic,stamp FROM chat_messages
                 WHERE student=? AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT 200""",(student,before,before))]
        rows.reverse()
        return {'messages':rows,'unread':unread,'has_older':len(rows)==200}

def mark_read(s,student,role,through):
    if type(through) is not int or through<0 or role not in ('student','teacher'):
        raise ValueError('invalid read cursor')
    initialize(s)
    with s.write() as db:
        maxid=db.execute('SELECT COALESCE(MAX(id),0) FROM chat_messages WHERE student=?',(student,)).fetchone()[0]
        db.execute("""INSERT INTO chat_read VALUES(?,?,?) ON CONFLICT(student,role)
              DO UPDATE SET through_id=MAX(through_id,excluded.through_id)""",(student,role,min(through,maxid)))

def close(s,student):
    initialize(s)
    with s.write() as db:
        prior=db.execute('SELECT COALESCE(MAX(last_id),0) FROM chat_batches WHERE student=?',(student,)).fetchone()[0]
        first,last=db.execute('SELECT MIN(id),MAX(id) FROM chat_messages WHERE student=? AND id>?',(student,prior)).fetchone()
        if first is None:
            return None
        pk=db.execute('INSERT INTO chat_batches(student,first_id,last_id,stamp) VALUES(?,?,?,?)',(student,first,last,clock())).lastrowid
        db.executemany('INSERT INTO chat_mail(batch_id,recipient) VALUES(?,?)',[(pk,'student'),(pk,'teacher')])
        return pk

def summary(db,batch):
    # Structured topics chosen by senders; do not export raw text, links or attachments.
    rows=[dict(r) for r in db.execute("""SELECT sender,topic,COUNT(*) AS count FROM chat_messages
         WHERE student=? AND id BETWEEN ? AND ? GROUP BY sender,topic ORDER BY sender,topic""",
         (batch['student'],batch['first_id'],batch['last_id']))]
    first,last=db.execute("""SELECT MIN(stamp),MAX(stamp) FROM chat_messages
         WHERE student=? AND id BETWEEN ? AND ?""",(batch['student'],batch['first_id'],batch['last_id'])).fetchone()
    return {'topics':rows,'from':first,'to':last}

def claim_mail(s):
    initialize(s)
    with s.write() as db:
        row=db.execute("""SELECT b.*,m.recipient FROM chat_mail m JOIN chat_batches b ON b.id=m.batch_id
             WHERE m.state='pending' ORDER BY b.id,m.recipient LIMIT 1""").fetchone()
        if not row:
            return None
        out=dict(row)
        out.update(summary(db,row))
        db.execute("UPDATE chat_mail SET state='claimed' WHERE batch_id=? AND recipient=?",(row['id'],row['recipient']))
        return out

def finish_mail(s,batch,recipient,state):
    if state not in ('sent','uncertain','skipped'):
        raise ValueError('invalid outcome')
    with s.write() as db:
        if not db.execute("UPDATE chat_mail SET state=? WHERE batch_id=? AND recipient=? AND state='claimed'",
                          (state,batch,recipient)).rowcount:
            raise RuntimeError('mail not claimed')
