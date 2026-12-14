"""One student / teacher conversation; transactional close and separate mail outboxes."""
from datetime import datetime, timezone
from .scheduling import Conflict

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
CREATE TABLE IF NOT EXISTS chat_mail_target(
 batch_id INTEGER NOT NULL, recipient TEXT NOT NULL, user_id INTEGER NOT NULL,
 address TEXT NOT NULL, consent TEXT NOT NULL, lang TEXT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0,
 stamp INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '',
 PRIMARY KEY(batch_id,recipient));
CREATE TABLE IF NOT EXISTS chat_agreements(
 id INTEGER PRIMARY KEY, student TEXT NOT NULL, first_id INTEGER NOT NULL, last_id INTEGER NOT NULL,
 summary TEXT NOT NULL, next_step TEXT NOT NULL, author TEXT NOT NULL CHECK(author IN ('student','teacher')),
 stamp INTEGER NOT NULL, superseded INTEGER NOT NULL DEFAULT 0,
 batch_id INTEGER UNIQUE REFERENCES chat_batches(id));
CREATE INDEX IF NOT EXISTS agreement_thread ON chat_agreements(student,id);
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

def pending_range(db,student):
    prior=db.execute('SELECT COALESCE(MAX(last_id),0) FROM chat_batches WHERE student=?',(student,)).fetchone()[0]
    return tuple(db.execute('SELECT MIN(id),MAX(id) FROM chat_messages WHERE student=? AND id>?',(student,prior)).fetchone())

def current_agreement(db,student):
    return db.execute('SELECT * FROM chat_agreements WHERE student=? AND superseded=0 ORDER BY id DESC LIMIT 1',(student,)).fetchone()

def view_agreement(db,student):
    row=current_agreement(db,student)
    first,last=pending_range(db,student)
    if row and row['batch_id'] is not None:
        latest=db.execute('SELECT MAX(id) FROM chat_batches WHERE student=?',(student,)).fetchone()[0]
        if first is not None or row['batch_id']!=latest:
            row=None
    result={'first_id':first,'last_id':last,'proposal':None}
    if row:
        result['proposal']={k:row[k] for k in ('id','first_id','last_id','summary','next_step','author','batch_id')}
        result['proposal']['stale']=row['batch_id'] is None and (first,last)!=(row['first_id'],row['last_id'])
    return result

def agreement(s,student):
    initialize(s)
    with s.connect() as db:
        db.execute('BEGIN')
        return view_agreement(db,student)

def propose(s,student,role,expected,through,summary_text,next_step):
    if role not in ('student','teacher') or (expected is not None and type(expected) is not int) or type(through) is not int:
        raise ValueError('invalid agreement')
    if not all(isinstance(t,str) and 0<len(t.strip())<=2000 for t in (summary_text,next_step)):
        raise ValueError('both agreement fields are required')
    summary_text,next_step=summary_text.strip(),next_step.strip()
    initialize(s)
    with s.write() as db:
        first,last=pending_range(db,student)
        if first is None or last!=through:
            raise Conflict('agreement_stale')
        current=current_agreement(db,student)
        if current and current['batch_id'] is not None:
            current=None
        if current and current['author']==role and current['last_id']==last and current['summary']==summary_text and current['next_step']==next_step:
            return view_agreement(db,student)
        if expected!=(current['id'] if current else None):
            raise Conflict('agreement_stale')
        if current:
            db.execute('UPDATE chat_agreements SET superseded=1 WHERE id=?',(current['id'],))
        db.execute('INSERT INTO chat_agreements(student,first_id,last_id,summary,next_step,author,stamp) VALUES(?,?,?,?,?,?,?)',
                   (student,first,last,summary_text,next_step,role,clock()))
        return view_agreement(db,student)

def approve(s,student,role,proposal_id,*,targets=None):
    if role not in ('student','teacher') or type(proposal_id) is not int:
        raise ValueError('invalid approval')
    initialize(s)
    with s.write() as db:
        row=db.execute('SELECT * FROM chat_agreements WHERE id=? AND student=?',(proposal_id,student)).fetchone()
        if not row:
            raise PermissionError('agreement unavailable')
        if row['author']==role:
            raise Conflict('other_party_required')
        if row['batch_id'] is not None:
            return {'batch':row['batch_id']}
        first,last=pending_range(db,student)
        if row['superseded'] or (first,last)!=(row['first_id'],row['last_id']):
            raise Conflict('agreement_stale')
        pk=queue_batch(db,student,first,last,targets=targets)
        db.execute('UPDATE chat_agreements SET batch_id=? WHERE id=?',(pk,proposal_id))
        return {'batch':pk}

def reject(s,student,role,proposal_id):
    if role not in ('student','teacher') or type(proposal_id) is not int:
        raise ValueError('invalid rejection')
    initialize(s)
    with s.write() as db:
        row=db.execute('SELECT * FROM chat_agreements WHERE id=? AND student=?',(proposal_id,student)).fetchone()
        if not row:
            raise PermissionError('agreement unavailable')
        if row['batch_id'] is not None or row['superseded']:
            raise Conflict('agreement_stale')
        db.execute('UPDATE chat_agreements SET superseded=1 WHERE id=?',(proposal_id,))
        return view_agreement(db,student)

def queue_batch(db,student,first,last,*,targets=None):
    pk=db.execute('INSERT INTO chat_batches(student,first_id,last_id,stamp) VALUES(?,?,?,?)',(student,first,last,clock())).lastrowid
    db.executemany('INSERT INTO chat_mail(batch_id,recipient) VALUES(?,?)',[(pk,'student'),(pk,'teacher')])
    for role, target in (targets or {}).items():
        if target:
            db.execute("INSERT INTO chat_mail_target(batch_id,recipient,user_id,address,consent,lang) VALUES(?,?,?,?,?,?)",
                       (pk,role,target["user_id"],target["address"],target["consent"],target["lang"]))
    return pk

def close(s,student,*,targets=None):
    initialize(s)
    with s.write() as db:
        first,last=pending_range(db,student)
        if first is None:
            return None
        current=current_agreement(db,student)
        if current and current['batch_id'] is None:
            raise Conflict('agreement_pending')
        return queue_batch(db,student,first,last,targets=targets)

def summary(db,batch):
    # Structured topics chosen by senders; do not export raw text, links or attachments.
    rows=[dict(r) for r in db.execute("""SELECT sender,topic,COUNT(*) AS count FROM chat_messages
         WHERE student=? AND id BETWEEN ? AND ? GROUP BY sender,topic ORDER BY sender,topic""",
         (batch['student'],batch['first_id'],batch['last_id']))]
    first,last=db.execute("""SELECT MIN(stamp),MAX(stamp) FROM chat_messages
         WHERE student=? AND id BETWEEN ? AND ?""",(batch['student'],batch['first_id'],batch['last_id'])).fetchone()
    approved=db.execute('SELECT summary,next_step FROM chat_agreements WHERE batch_id=? AND student=?',(batch['id'],batch['student'])).fetchone()
    return {'topics':rows,'from':first,'to':last,'agreement':dict(approved) if approved else None}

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
