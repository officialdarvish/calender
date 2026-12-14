"""Business outbox schema shared by auth and schedule databases; no SMTP here."""
import json
import time
DDL="""CREATE TABLE IF NOT EXISTS admin_events (
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL,
 created INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
 attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL,
 stamp INTEGER NOT NULL, error TEXT NOT NULL DEFAULT '');
 CREATE INDEX IF NOT EXISTS admin_events_due ON admin_events(state,due);"""
KINDS=('account','booking','cancel','payment')
INTERNAL_KINDS=KINDS+('student_receipt',)

def enqueue(db, event, kind, payload, *, django=False):
    if kind not in INTERNAL_KINDS:
        raise ValueError('invalid event')
    clock=time.time_ns()
    sql="INSERT OR IGNORE INTO admin_events(id,kind,payload,created,due,stamp) VALUES(?,?,?,?,?,?)"
    if django:
        sql=sql.replace('?','%s')
    db.execute(sql,(event,kind,json.dumps(payload,ensure_ascii=False),clock,clock//10**9,clock//10**9))

def booking(db,pk,student,start,duration,zone):
    enqueue(db,'booking:'+str(pk),'booking',{'booking':pk,'student':student,'start':start,'duration':duration,'zone':zone})

def cancellation(db,pk,student,actor,start):
    enqueue(db,'cancel:'+str(pk),'cancel',{'booking':pk,'student':student,'actor':actor,'start':start})

def payment(db,order,provider,reference,amount,currency):
    if provider=='fixture':
        return
    enqueue(db,'payment:'+provider+':'+reference,'payment',{'order':order,'provider':provider,'reference':reference,'amount':amount,'currency':currency,'status':'confirmed'})


def student_receipt(db, order, payload):
    enqueue(db,'student-receipt:'+str(order),'student_receipt',payload)
