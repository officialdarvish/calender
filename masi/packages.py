"""Package entitlements and trial/policy ledger; all writes use Schedule.write()."""
import json
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from .scheduling import Conflict, epoch, TRIAL_DURATION
from .pricing import normalize, snapshot
from .extras import validate_context, save_context, LANGS

POLICY_TEXT="""Cancellation & Rescheduling Policy

I understand that unexpected situations can arise.

Rescheduling
- Please reschedule at least 12 hours before your lesson.
- Two late reschedulings per package are free.
- Further late rescheduling costs 50% of the lesson price.

Cancellation
- Please notify me at least 12 hours before your lesson.
- One late cancellation or cancellation without notice per package can be rescheduled for free.
- Further late cancellations cannot be rescheduled or refunded.

These allowances reset with each new lesson package.

Thank you for respecting our time and your learning journey."""

FIXED=(10,15,20,30)
MAX_COUNT=100
DDL='''
CREATE TABLE IF NOT EXISTS package_prices(duration INTEGER NOT NULL, kind TEXT NOT NULL, amount TEXT, revision INTEGER NOT NULL, PRIMARY KEY(duration,kind));
CREATE TABLE IF NOT EXISTS package_orders(order_id TEXT PRIMARY KEY REFERENCES class_orders(id), duration INTEGER NOT NULL, count INTEGER NOT NULL, kind TEXT NOT NULL, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS package_credits(order_id TEXT PRIMARY KEY REFERENCES package_orders(order_id), student TEXT NOT NULL, remaining INTEGER NOT NULL CHECK(remaining>=0), late_moves INTEGER NOT NULL DEFAULT 0, late_cancels INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS package_bookings(booking_id INTEGER PRIMARY KEY REFERENCES bookings(id), order_id TEXT NOT NULL REFERENCES package_credits(order_id), unit_amount TEXT NOT NULL, released INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS trial_bookings(student TEXT PRIMARY KEY, booking_id INTEGER UNIQUE NOT NULL, answers TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trial_questions(lang TEXT PRIMARY KEY, questions TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS package_late_move_requests(id INTEGER PRIMARY KEY, booking_id INTEGER NOT NULL, old_start INTEGER NOT NULL, target INTEGER NOT NULL, fee TEXT NOT NULL, zone TEXT NOT NULL, language TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', actor TEXT, UNIQUE(booking_id,old_start,target));
CREATE TABLE IF NOT EXISTS package_policy_events(id INTEGER PRIMARY KEY, booking_id INTEGER NOT NULL, order_id TEXT NOT NULL, kind TEXT NOT NULL, stamp INTEGER NOT NULL, fee TEXT, UNIQUE(booking_id,kind));
'''

# Only the three topics requested by the owner; no invented answer choices.
TOPICS={
 'en':('Learning goal','Current level','Age range'), 'fa':('هدف یادگیری','سطح فعلی','بازه سنی'),
 'zh':('学习目标','当前水平','年龄范围'), 'tr':('Öğrenme hedefi','Mevcut seviye','Yaş aralığı'),
 'ru':('Цель обучения','Текущий уровень','Возрастная группа'), 'uk':('Мета навчання','Поточний рівень','Вікова група'),
 'ar':('هدف التعلم','المستوى الحالي','الفئة العمرية'),
}
FIELDS=('goal','level','age')

def questions(db,lang):
    if lang not in LANGS: raise ValueError('invalid language')
    row=db.execute('SELECT questions FROM trial_questions WHERE lang=?',(lang,)).fetchone()
    return json.loads(row[0]) if row else [{"id":k,"label":v,"options":[]} for k,v in zip(FIELDS,TOPICS[lang])]

def set_questions(db,lang,values):
    if lang not in LANGS or not isinstance(values,list) or len(values)!=3: raise ValueError('invalid questions')
    cleaned=[]
    for key,q in zip(FIELDS,values):
        if not isinstance(q,dict) or set(q)!={'id','label','options'} or q['id']!=key or not isinstance(q['label'],str) or not 1<=len(q['label'].strip())<=200 or not isinstance(q['options'],list) or len(q['options'])>30: raise ValueError('invalid question')
        if any(not isinstance(o,str) or not 1<=len(o.strip())<=150 for o in q['options']): raise ValueError('invalid option')
        opts=[o.strip() for o in q['options']]
        if len(set(opts))!=len(opts): raise ValueError('duplicate options')
        cleaned.append({'id':key,'label':q['label'].strip(),'options':opts})
    db.execute('INSERT INTO trial_questions VALUES(?,?) ON CONFLICT(lang) DO UPDATE SET questions=excluded.questions',(lang,json.dumps(cleaned,ensure_ascii=False)))
    return cleaned

def eligible(db,student):
    return not (db.execute('SELECT 1 FROM bookings WHERE student=? LIMIT 1',(student,)).fetchone() or db.execute('SELECT 1 FROM trial_bookings WHERE student=?',(student,)).fetchone() or db.execute("SELECT 1 FROM class_orders WHERE student=? AND (payment_state='paid' OR state='held')",(student,)).fetchone())

def trial(s,student,begin,zone,lang,answers,*,now=None):
    validate_context(zone,lang)
    t=epoch(begin)
    with s.write() as db:
        from .orders import expire
        clock=int(s._now(now));expire(db,clock)
        if not eligible(db,student): raise Conflict('trial_ineligible')
        if not isinstance(answers,dict) or set(answers)!=set(FIELDS): raise ValueError('invalid answers')
        clean={}
        for q in questions(db,lang):
            a=answers[q['id']]
            if not isinstance(a,str) or not 1<=len(a.strip())<=500 or (q['options'] and a.strip() not in q['options']): raise ValueError('invalid answer')
            clean[q['id']]=a.strip()
        if (state:=s._state(db,t,TRIAL_DURATION,clock))!='free': raise Conflict(state)
        bid=db.execute('INSERT INTO bookings(student,start,duration) VALUES(?,?,?)',(student,t,TRIAL_DURATION)).lastrowid
        db.execute('INSERT INTO trial_bookings VALUES(?,?,?)',(student,bid,json.dumps({'language':lang,'answers':clean},ensure_ascii=False)))
        snapshot(db,bid,{'amount':'0','currency':'USD','revision':0})
        save_context(db,bid,zone,lang)
        from .admin_events import booking
        booking(db,bid,student,t,TRIAL_DURATION,zone)
        return bid

def prices(db):
    out={str(d):{k:{'amount':None,'revision':0} for k in (*map(str,FIXED),'custom')} for d in (25,50)}
    for r in db.execute('SELECT * FROM package_prices'):
        out[str(r['duration'])][r['kind']]={'amount':r['amount'],'revision':r['revision']}
    return out

def set_prices(db,values):
    old=prices(db)
    if not isinstance(values,dict) or set(values)!=set(old): raise ValueError('invalid package prices')
    for d,groups in old.items():
        if not isinstance(values[d],dict) or set(values[d])!=set(groups): raise ValueError('invalid package prices')
        for k,q in groups.items():
            amount,_=normalize(values[d][k])
            if amount!=q['amount']:
                db.execute('INSERT INTO package_prices VALUES(?,?,?,?) ON CONFLICT(duration,kind) DO UPDATE SET amount=excluded.amount,revision=excluded.revision',(int(d),k,amount,q['revision']+1))
    return prices(db)

def quote(db,duration,count,kind):
    if type(duration) is not int or duration not in (25,50) or type(count) is not int or not 5<=count<=MAX_COUNT or kind not in ('fixed','custom') or (kind=='fixed' and count not in FIXED) or (kind=='custom' and count % 5): raise ValueError('invalid package')
    q=prices(db)[str(duration)][str(count) if kind=='fixed' else 'custom']
    total=Decimal(q['amount'])*(count if kind=='custom' else 1) if q['amount'] is not None else None
    if total is not None and total>=Decimal('1000000000000'): raise ValueError('invalid package total')
    return {'amount':format(total,'f') if total is not None else None,'currency':'USD','revision':q['revision']}

def unit_amount(total,count):
    # Keep the exact package total authoritative; per-lesson policy fee rounded to cents.
    return format(Decimal(total)/count,'.12f')

def grant(db,order,student):
    pkg=order.get('package')
    if not pkg: return
    db.execute('INSERT INTO package_credits(order_id,student,remaining) VALUES(?,?,?)',(order['id'],student,pkg['count']-len(order['lessons'])))

def attach(db,bid,order_id,amount):
    db.execute('INSERT INTO package_bookings(booking_id,order_id,unit_amount) VALUES(?,?,?)',(bid,order_id,amount))

def credits(db,student):
    return [dict(r) for r in db.execute('''SELECT c.*,p.duration,p.count,o.total FROM package_credits c JOIN package_orders p ON p.order_id=c.order_id JOIN class_orders o ON o.id=c.order_id WHERE c.student=? ORDER BY o.created DESC''',(student,))]

def reserve(s,student,order_id,token,begin,zone,lang,*,now=None):
    validate_context(zone,lang)
    if not isinstance(token,str) or not 1<=len(token)<=128 or not isinstance(order_id,str): raise ValueError('invalid request')
    t=epoch(begin)
    with s.write() as db:
        c=db.execute('''SELECT c.*,p.duration,p.count,p.revision,o.total FROM package_credits c JOIN package_orders p ON p.order_id=c.order_id JOIN class_orders o ON o.id=c.order_id WHERE c.order_id=? AND c.student=? AND o.payment_state='paid' ''',(order_id,student)).fetchone()
        if not c: raise PermissionError('package unavailable')
        old=db.execute('SELECT * FROM requests WHERE student=? AND token=?',(student,token)).fetchone()
        if old:
            link=db.execute('SELECT order_id FROM package_bookings WHERE booking_id=?',(old['booking_id'],)).fetchone()
            if old['operation']!='credit' or old['start']!=t or not link or link[0]!=order_id: raise Conflict('idempotency key reused')
            return old['booking_id']
        if not c['remaining']: raise Conflict('no_credits')
        if (state:=s._state(db,t,c['duration'],s._now(now)))!='free': raise Conflict(state)
        bid=db.execute('INSERT INTO bookings(student,start,duration) VALUES(?,?,?)',(student,t,c['duration'])).lastrowid
        amount=unit_amount(c['total'],c['count'])
        attach(db,bid,order_id,amount)
        snapshot(db,bid,{'amount':str(Decimal(amount).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)),'currency':'USD','revision':c['revision']})
        save_context(db,bid,zone,lang)
        db.execute('UPDATE package_credits SET remaining=remaining-1 WHERE order_id=?',(order_id,))
        db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?)',(student,token,'credit',t,c['duration'],0,bid))
        from .admin_events import booking
        booking(db,bid,student,t,c['duration'],zone)
        return bid

def link(db,bid):
    return db.execute('SELECT b.*,c.late_moves,c.late_cancels,p.count,o.total FROM package_bookings b JOIN package_credits c ON c.order_id=b.order_id JOIN package_orders p ON p.order_id=c.order_id JOIN class_orders o ON o.id=c.order_id WHERE booking_id=?',(bid,)).fetchone()

def check_move(db,row,duration,target,clock):
    p=link(db,row['id'])
    if (p or db.execute('SELECT 1 FROM trial_bookings WHERE booking_id=?',(row['id'],)).fetchone()) and row['duration']!=duration: raise Conflict('order_duration_immutable')
    if not p or row['start']==target or row['start']-clock>=43200: return
    if p['late_moves']>=2:
        fee=late_fee(p)
        # Do not charge or alter the booking automatically. Teacher can coordinate manually.
        raise Conflict('late_move_fee_required:'+fee+' USD')
    db.execute('UPDATE package_credits SET late_moves=late_moves+1 WHERE order_id=?',(p['order_id'],))

def cancellation(db,row,clock,*,teacher=False,no_show=False):
    p=link(db,row['id'])
    if not p or p['released']: return
    late=no_show or row['start']-clock<43200
    restore=(teacher and not no_show) or not late or p['late_cancels']<1
    if late and (not teacher or no_show):
        db.execute('UPDATE package_credits SET late_cancels=late_cancels+1 WHERE order_id=?',(p['order_id'],))
    if restore:
        db.execute('UPDATE package_credits SET remaining=remaining+1 WHERE order_id=?',(p['order_id'],))
    db.execute('UPDATE package_bookings SET released=1 WHERE booking_id=?',(row['id'],))
    db.execute('INSERT INTO package_policy_events(booking_id,order_id,kind,stamp) VALUES(?,?,?,?)',(row['id'],p['order_id'],'no_show' if no_show else 'cancel',int(clock)))

def mark_no_show(s,bid,*,now=None):
    with s.write() as db:
        b=db.execute('SELECT * FROM bookings WHERE id=? AND cancelled=0',(bid,)).fetchone()
        if not b or not link(db,bid): raise PermissionError('booking unavailable')
        clock=s._now(now)
        if clock<b['start']+b['duration']*60: raise Conflict('class_not_finished')
        cancellation(db,b,clock,teacher=True,no_show=True)
        db.execute('UPDATE bookings SET cancelled=1 WHERE id=?',(bid,))


def late_fee(p):
    return format((Decimal(p['total'])/p['count']/2).quantize(Decimal('.01'),rounding=ROUND_HALF_UP),'f')

def request_late_move(s,student,bid,target,zone,lang,*,now=None):
    validate_context(zone,lang);target=epoch(target)
    with s.write() as db:
        row=db.execute('SELECT * FROM bookings WHERE id=? AND student=? AND cancelled=0',(bid,student)).fetchone()
        p=link(db,bid);clock=s._now(now)
        if not row or not p: raise PermissionError('booking unavailable')
        if not 0<row['start']-clock<43200 or p['late_moves']<2 or target==row['start']: raise Conflict('late_move_not_required')
        if (state:=s._state(db,target,row['duration'],clock,bid))!='free': raise Conflict(state)
        fee=late_fee(p)
        db.execute('INSERT OR IGNORE INTO package_late_move_requests(booking_id,old_start,target,fee,zone,language) VALUES(?,?,?,?,?,?)',(bid,row['start'],target,fee,zone,lang))
        return dict(db.execute('SELECT id,fee,state FROM package_late_move_requests WHERE booking_id=? AND old_start=? AND target=?',(bid,row['start'],target)).fetchone())

def late_move_requests(db,student=None):
    return [dict(r) for r in db.execute('''SELECT r.*, b.student,b.duration FROM package_late_move_requests r JOIN bookings b ON b.id=r.booking_id WHERE r.state='pending' AND b.cancelled=0 AND r.old_start=b.start AND (? IS NULL OR b.student=?) ORDER BY r.id DESC''',(student,student))]

def decide_late_move(s,actor,pk,approve,*,fee_received=False,now=None):
    if type(approve) is not bool: raise ValueError('invalid decision')
    with s.write() as db:
        r=db.execute('SELECT * FROM package_late_move_requests WHERE id=?',(pk,)).fetchone()
        if not r: raise PermissionError('request unavailable')
        if r['state']!='pending': return r['state']
        if not approve:
            db.execute("UPDATE package_late_move_requests SET state='declined',actor=? WHERE id=?",(actor,pk));return 'declined'
        if fee_received is not True: raise Conflict('late_move_fee_confirmation_required')
        b=db.execute('SELECT * FROM bookings WHERE id=? AND cancelled=0',(r['booking_id'],)).fetchone()
        clock=s._now(now);p=link(db,r['booking_id'])
        if not b or b['start']!=r['old_start'] or b['start']<=clock or not p: raise Conflict('booking_changed')
        if (state:=s._state(db,r['target'],b['duration'],clock,b['id']))!='free': raise Conflict(state)
        # Staff explicitly attests to receipt of the offline fee. No payment API is called.
        db.execute('UPDATE bookings SET start=? WHERE id=?',(r['target'],b['id']))
        save_context(db,b['id'],r['zone'],r['language'])
        db.execute("UPDATE package_late_move_requests SET state='approved',actor=? WHERE id=?",(actor,pk))
        db.execute("UPDATE package_late_move_requests SET state='declined',actor=? WHERE booking_id=? AND old_start=? AND state='pending'",(actor,b['id'],r['old_start']))
        return 'approved'
