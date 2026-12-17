"""Atomic multi-lesson holds. No transport is enabled by this module."""
import json
import secrets
from decimal import Decimal
from datetime import datetime
from .scheduling import Conflict, epoch
from .pricing import quote, snapshot
from .extras import validate_context, save_context

DDL="""
CREATE TABLE IF NOT EXISTS class_orders(
 id TEXT PRIMARY KEY, student TEXT NOT NULL, token TEXT NOT NULL, fingerprint TEXT NOT NULL,
 created INTEGER NOT NULL, expires INTEGER NOT NULL, currency TEXT NOT NULL, total TEXT NOT NULL,
 zone TEXT NOT NULL, language TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('held','confirmed','expired','cancelled')),
 payment_state TEXT NOT NULL CHECK(payment_state IN ('pending','paid','failed','review')),
 UNIQUE(student,token));
CREATE TABLE IF NOT EXISTS order_lessons(
 order_id TEXT NOT NULL REFERENCES class_orders(id), position INTEGER NOT NULL,
 start INTEGER NOT NULL, duration INTEGER NOT NULL, amount TEXT NOT NULL,
 currency TEXT NOT NULL, revision INTEGER NOT NULL, booking_id INTEGER,
 PRIMARY KEY(order_id,position));
CREATE INDEX IF NOT EXISTS held_slots ON order_lessons(start);
CREATE TABLE IF NOT EXISTS order_payment_rail(
 order_id TEXT PRIMARY KEY REFERENCES class_orders(id), rail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS payment_attempts(
 provider TEXT NOT NULL, reference TEXT NOT NULL, order_id TEXT NOT NULL,
 outcome TEXT NOT NULL, PRIMARY KEY(provider,reference));
CREATE TABLE IF NOT EXISTS payment_events(
 provider TEXT NOT NULL, event_id TEXT NOT NULL, order_id TEXT NOT NULL,
 outcome TEXT NOT NULL, PRIMARY KEY(provider,event_id));
"""

class SelectionConflict(Conflict):
    def __init__(self,index,reason,price=None):
        super().__init__(reason)
        self.index=index
        self.price=price

def expire(db,clock):
    db.execute("UPDATE class_orders SET state='expired' WHERE state='held' AND expires<=?",(clock,))

def occupied(db,start,duration,clock,ignore_order=''):
    return db.execute("""SELECT 1 FROM order_lessons l JOIN class_orders o ON o.id=l.order_id
      WHERE o.state='held' AND o.expires>? AND o.id<>?
      AND l.start<? AND l.start+l.duration*60>? LIMIT 1""",(clock,ignore_order,start+duration*60,start)).fetchone()

def read(db,pk,student=None):
    row=db.execute("SELECT * FROM class_orders WHERE id=? AND (? IS NULL OR student=?)",(pk,student,student)).fetchone()
    if not row:
        raise PermissionError('order unavailable')
    result=dict(row)
    for k in ('student','token','fingerprint'):
        result.pop(k,None)
    result['lessons']=[dict(r) for r in db.execute("SELECT position,start,duration,amount,currency,revision,booking_id FROM order_lessons WHERE order_id=? ORDER BY position",(pk,))]
    pkg=db.execute('SELECT duration,count,kind,revision FROM package_orders WHERE order_id=?',(pk,)).fetchone()
    if pkg:
        result['package']=dict(pkg)
        credit=db.execute('SELECT remaining FROM package_credits WHERE order_id=?',(pk,)).fetchone()
        result['package']['remaining']=credit[0] if credit else None
    return result

def create(s,student,token,items,zone,language,*,now=None,ttl=900,payable=None):
    if not isinstance(token,str) or not 1<=len(token)<=128 or not isinstance(items,list) or not 1<=len(items)<=20:
        raise ValueError('invalid order')
    if not 60<=ttl<=1800:
        raise ValueError('invalid hold length')
    validate_context(zone,language)
    parsed=[]
    for i,item in enumerate(items):
        if not isinstance(item,dict) or set(item)!={'start','duration','price_revision'}:
            raise ValueError('invalid lesson')
        start=epoch(datetime.fromisoformat(item['start']))
        duration,revision=item['duration'],item['price_revision']
        if type(duration) is not int or duration not in (25,50) or type(revision) is not int or revision<0:
            raise ValueError('invalid lesson')
        parsed.append((start,duration,revision))
    fingerprint=json.dumps(parsed,separators=(',',':'))
    with s.write() as db:
        clock=int(s._now(now))
        expire(db,clock)
        previous=db.execute('SELECT id,fingerprint FROM class_orders WHERE student=? AND token=?',(student,token)).fetchone()
        if previous:
            if previous['fingerprint']!=fingerprint:
                raise Conflict('idempotency key reused')
            return read(db,previous['id'],student)
        chosen=[]
        currency=None
        total=Decimal(0)
        for i,(start,duration,rev) in enumerate(parsed):
            q=quote(db,duration)
            if q['revision']!=rev:
                raise SelectionConflict(i,'price_changed',q)
            if q['amount'] is None:
                raise SelectionConflict(i,'price_unannounced',q)
            if currency is not None and currency!=q['currency']:
                raise SelectionConflict(i,'mixed_currency')
            if any(start<b+d*60 and b<start+duration*60 for b,d,_ in chosen):
                raise SelectionConflict(i,'selection_overlap')
            status=s._state(db,start,duration,clock)
            if status!='free':
                raise SelectionConflict(i,status)
            currency=q['currency']
            total+=Decimal(q['amount'])
            chosen.append((start,duration,q))
        if payable and not payable(total,currency):
            raise SelectionConflict(len(chosen)-1,'unsupported_payment_currency')
        pk=secrets.token_urlsafe(24)
        # Holds must never outlive the earliest start.
        expires=min(clock+ttl,min(x[0] for x in chosen))
        db.execute("INSERT INTO class_orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
          (pk,student,token,fingerprint,clock,expires,currency,format(total,'f'),zone,language,'held','pending'))
        db.executemany("INSERT INTO order_lessons VALUES(?,?,?,?,?,?,?,NULL)",
          [(pk,i,a,b,q['amount'],q['currency'],q['revision']) for i,(a,b,q) in enumerate(chosen)])
        return read(db,pk,student)

def create_package(s,student,token,package,items,zone,language,*,now=None,ttl=900,payable=None):
    from . import packages
    if not isinstance(token,str) or not 1<=len(token)<=128 or not isinstance(package,dict) or set(package)!={'duration','count','kind','revision'} or not isinstance(items,list) or len(items)>packages.MAX_COUNT or not 60<=ttl<=1800:
        raise ValueError('invalid package order')
    validate_context(zone,language)
    d,n,kind,rev=(package[k] for k in ('duration','count','kind','revision'))
    if type(rev) is not int or rev<0 or type(n) is not int or len(items)>n: raise ValueError('invalid package selection')
    if any(not isinstance(i,str) for i in items): raise ValueError('invalid time')
    parsed=[epoch(datetime.fromisoformat(i)) for i in items]
    fingerprint=json.dumps(['package',d,n,kind,rev,parsed],separators=(',',':'))
    with s.write() as db:
        clock=int(s._now(now));expire(db,clock)
        old=db.execute('SELECT id,fingerprint FROM class_orders WHERE student=? AND token=?',(student,token)).fetchone()
        if old:
            if old['fingerprint']!=fingerprint: raise Conflict('idempotency key reused')
            return read(db,old['id'],student)
        q=packages.quote(db,d,n,kind)
        if q['revision']!=rev: raise Conflict('price_changed')
        if q['amount'] is None: raise Conflict('price_unannounced')
        if payable and not payable(Decimal(q['amount']),'USD'): raise Conflict('unsupported_payment_currency')
        for i,t in enumerate(parsed):
            if any(t<b+d*60 and b<t+d*60 for b in parsed[:i]): raise SelectionConflict(i,'selection_overlap')
            if (state:=s._state(db,t,d,clock))!='free': raise SelectionConflict(i,state)
        pk=secrets.token_urlsafe(24)
        expires=min([clock+ttl,*parsed])
        db.execute('INSERT INTO class_orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(pk,student,token,fingerprint,clock,expires,'USD',q['amount'],zone,language,'held','pending'))
        db.execute('INSERT INTO package_orders VALUES(?,?,?,?,?)',(pk,d,n,kind,rev))
        amount=packages.unit_amount(q['amount'],n)
        db.executemany('INSERT INTO order_lessons VALUES(?,?,?,?,?,?,?,NULL)',[(pk,i,t,d,amount,'USD',rev) for i,t in enumerate(parsed)])
        return read(db,pk,student)

def get(s,student,pk,*,now=None):
    with s.write() as db:
        expire(db,int(s._now(now)))
        return read(db,pk,student)

def cancel(s,student,pk,*,now=None):
    with s.write() as db:
        expire(db,int(s._now(now)))
        row=read(db,pk,student)
        if row['state']=='held':
            db.execute("UPDATE class_orders SET state='cancelled' WHERE id=?",(pk,))
        return read(db,pk,student)

def lock_rail(db,pk,rail):
    # Existing PayPal mappings predate the rail ledger.
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paypal_sandbox_orders'").fetchone() and db.execute("SELECT 1 FROM paypal_sandbox_orders WHERE local_id=?",(pk,)).fetchone():
        if rail!='paypal':
            raise Conflict('payment_method_locked')
    db.execute("INSERT OR IGNORE INTO order_payment_rail VALUES(?,?)",(pk,rail))
    if db.execute("SELECT rail FROM order_payment_rail WHERE order_id=?",(pk,)).fetchone()[0]!=rail:
        raise Conflict('payment_method_locked')

def settle_verified(s,pk,provider,event_id,reference,amount,currency,*,success=True,force_review=False,now=None):
    """Internal boundary: caller MUST verify provider authenticity, recipient and reference.
    Never expose directly as an HTTP endpoint. No refunds or transfers are initiated."""
    if provider not in ('paypal','ton','fixture') or not all(isinstance(x,str) and 1<=len(x)<=200 for x in (event_id,reference)):
        raise ValueError('invalid payment evidence')
    if provider=='fixture' and now is None:
        raise ValueError('fixture evidence requires an explicit test clock')
    with s.write() as db:
        return settle_locked(s,db,pk,provider,event_id,reference,amount,currency,success=success,force_review=force_review,now=now)

def settle_locked(s,db,pk,provider,event_id,reference,amount,currency,*,success=True,force_review=False,now=None,actual_payment=None):
    """Internal trusted adapter boundary; caller holds Schedule.write()."""
    clock=int(s._now(now))
    expire(db,clock)
    row=read(db,pk)
    if provider=='paypal':
        lock_rail(db,pk,'paypal')
    existing=db.execute('SELECT * FROM payment_events WHERE provider=? AND event_id=?',(provider,event_id)).fetchone()
    if existing:
        if existing['order_id']!=pk:
            raise Conflict('event reused')
        return read(db,pk)
    used=db.execute('SELECT * FROM payment_attempts WHERE provider=? AND reference=?',(provider,reference)).fetchone()
    if used:
        if used['order_id']!=pk:
            raise Conflict('payment reference reused')
        outcome=used['outcome']
        if success and outcome=='failed' and not (row.get('package') and row['payment_state']=='paid'):
            outcome='review'
            db.execute("UPDATE class_orders SET payment_state='review' WHERE id=?",(pk,))
            db.execute("UPDATE payment_attempts SET outcome='review' WHERE provider=? AND reference=?",(provider,reference))
        db.execute('INSERT INTO payment_events VALUES(?,?,?,?)',(provider,event_id,pk,outcome))
        return read(db,pk)
    if row.get('package') and row['payment_state']=='paid':
        outcome='review' if success else 'failed'
        db.execute('INSERT INTO payment_attempts VALUES(?,?,?,?)',(provider,reference,pk,outcome))
        db.execute('INSERT INTO payment_events VALUES(?,?,?,?)',(provider,event_id,pk,outcome))
        return read(db,pk)
    if not success:
        outcome='failed'
        if row['state']=='held':
            db.execute("UPDATE class_orders SET state='cancelled',payment_state='failed' WHERE id=?",(pk,))
    else:
        try:
            exact=Decimal(amount).is_finite() and Decimal(amount)==Decimal(row['total']) and currency==row['currency']
        except Exception:
            exact=False
        if force_review or row['state']!='held' or not exact or any(l['start']<=clock for l in row['lessons']):
            outcome='review'
            db.execute("UPDATE class_orders SET payment_state='review' WHERE id=?",(pk,))
            if row['state']=='held':
                db.execute("UPDATE class_orders SET state='cancelled' WHERE id=?",(pk,))
        else:
            # The hold was acquired before payment. Closing a teacher window
            # does not erase the existing hold; no other booking can overlap it.
            owner=db.execute("SELECT student FROM class_orders WHERE id=?",(pk,)).fetchone()['student']
            db.execute("UPDATE class_orders SET state='confirmed',payment_state='paid' WHERE id=?",(pk,))
            from . import packages
            packages.grant(db,row,owner)
            for lesson in row['lessons']:
                bid=db.execute("INSERT INTO bookings(student,start,duration) VALUES(?,?,?)",(owner,lesson['start'],lesson['duration'])).lastrowid
                if row.get('package'):
                    packages.attach(db,bid,pk,lesson['amount'])
                    from decimal import ROUND_HALF_UP
                    snapshot(db,bid,{**lesson,'amount':str(Decimal(lesson['amount']).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))})
                else:
                    snapshot(db,bid,lesson)
                save_context(db,bid,row['zone'],row['language'])
                from .admin_events import booking
                booking(db,bid,owner,lesson['start'],lesson['duration'],row['zone'])
                db.execute("UPDATE order_lessons SET booking_id=? WHERE order_id=? AND position=?",(bid,pk,lesson['position']))
            from .admin_events import payment
            payment(db,pk,provider,reference,*(actual_payment or (row['total'],row['currency'])))
            outcome='paid'
    db.execute('INSERT INTO payment_attempts VALUES(?,?,?,?)',(provider,reference,pk,outcome))
    db.execute('INSERT INTO payment_events VALUES(?,?,?,?)',(provider,event_id,pk,outcome))
    return read(db,pk)
