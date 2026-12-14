"""Owner-only administrative email, using the existing outbound worker.
Recipient is explicitly selected from the current verified owner account.
No pre-enable backlog or guessed address is delivered."""
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.utils.crypto import constant_time_compare
from . import mail_queue, mail_transport, admin_events

def initialize():
    mail_queue.initialize()
    with connection.cursor() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS admin_mail_config (
         id INTEGER PRIMARY KEY CHECK(id=1), user_id INTEGER NOT NULL,
         fingerprint TEXT NOT NULL, lang TEXT NOT NULL, enabled TEXT NOT NULL)""")

def config():
    initialize()
    with connection.cursor() as c:
        c.execute("SELECT user_id,fingerprint,lang,enabled FROM admin_mail_config WHERE id=1")
        row=c.fetchone()
    if not row:
        return None
    return {'user_id':row[0],'fingerprint':row[1],'lang':row[2],'enabled':json.loads(row[3])}

def recipient(cfg):
    if not cfg:
        return None
    u=get_user_model().objects.filter(pk=cfg['user_id'],is_active=True,is_superuser=True,is_staff=True).first()
    if not u or not mail_queue.verified(u) or not constant_time_compare(cfg['fingerprint'],mail_queue.address(u)):
        return None
    return u

def configure(u,values):
    if not u.is_active or not u.is_staff or not u.is_superuser:
        raise PermissionError()
    if not isinstance(values,dict) or set(values)!={'recipient','enabled','lang'} or type(values['recipient']) is not bool or values['lang'] not in ('fa','en') or not isinstance(values['enabled'],dict) or set(values['enabled'])!=set(admin_events.KINDS) or any(type(v) is not bool for v in values['enabled'].values()):
        raise ValueError('invalid settings')
    if values['recipient'] and not mail_queue.verified(u):
        raise ValueError('recipient_not_verified')
    if not values['recipient'] and any(values['enabled'].values()):
        raise ValueError('recipient_required')
    initialize()
    with transaction.atomic(),connection.cursor() as c:
        c.execute("INSERT OR IGNORE INTO admin_mail_config VALUES(1,0,'','fa','{}')")
        old=config()
        same=old and old['user_id']==u.pk and constant_time_compare(old['fingerprint'],mail_queue.address(u))
        import time
        stamp=time.time_ns()
        enabled={k:(old['enabled'].get(k) if same and old['enabled'].get(k) else stamp) for k,v in values['enabled'].items() if v}
        c.execute("UPDATE admin_mail_config SET user_id=%s,fingerprint=%s,lang=%s,enabled=%s WHERE id=1",
                  [u.pk if values['recipient'] else 0,mail_queue.address(u) if values['recipient'] else '',values['lang'],json.dumps(enabled)])

@contextmanager
def cursor(s,auth,write=False):
    if auth:
        initialize()
        if write:
            with transaction.atomic(),connection.cursor() as c:
                yield c
        else:
            with connection.cursor() as c:
                yield c
    else:
        with (s.write() if write else s.connect()) as c:
            yield c

def execute(c,auth,sql,args=()):
    if auth:
        c.execute(sql.replace('?','%s'),args)
        return c
    return c.execute(sql,args)

def claim(s,auth):
    stamp=mail_queue.now()
    with cursor(s,auth,True) as c:
        execute(c,auth,"UPDATE admin_events SET state='uncertain',error='worker_interrupted',stamp=? WHERE state='claimed' AND stamp<?",(stamp,stamp-1800))
        result=execute(c,auth,"""UPDATE admin_events SET state='claimed',attempts=attempts+1,stamp=?
         WHERE id=(SELECT id FROM admin_events WHERE state='pending' AND due<=? ORDER BY created,id LIMIT 1)
         RETURNING id,kind,payload,created,attempts""",(stamp,stamp)).fetchone()
        return dict(zip(('id','kind','payload','created','attempts'),result)) if result else None

def finish(s,auth,job,state,error):
    stamp=mail_queue.now()
    state,error,due=mail_queue.outcome(job['attempts'],state,error,stamp)
    with cursor(s,auth,True) as c:
        execute(c,auth,"UPDATE admin_events SET state=?,error=?,due=?,stamp=?,payload=CASE WHEN ?='pending' THEN payload ELSE '{}' END WHERE id=? AND state='claimed'",
                (state,error,due,stamp,state,job['id']))
    return state

def message(job,cfg,u):
    p=json.loads(job['payload'])
    fa=cfg['lang']=='fa'
    labels={'account':('حساب جدید ثبت شد','New account registered'),'booking':('کلاس رزرو شد','Class booked'),'cancel':('کلاس لغو شد','Class cancelled'),'payment':('پرداخت تأیید شد','Payment confirmed')}
    subject='Masi English — '+labels[job['kind']][0 if fa else 1]
    def label(a,b,v): return (a if fa else b)+': '+str(v)
    def moment(stamp,zone):
        return datetime.fromtimestamp(stamp,timezone.utc).astimezone(ZoneInfo(zone)).isoformat(timespec='minutes')+' ('+zone+')'
    if job['kind']=='account':
        lines=[label('شناسه','ID',p['id']),label('نام','Name',p['name']),label('ایمیل','Email',p['email']),label('وضعیت هنگام ایجاد','Status at creation','تأیید نشده' if fa else 'Unverified')]
    elif job['kind']=='booking':
        lines=[label('رزرو','Booking',p['booking']),label('شاگرد','Student ID',p['student']),label('مدت (دقیقه)','Duration (minutes)',p['duration']),label('زمان مدرس','Teacher time',moment(p['start'],'Asia/Tehran')),label('زمان شاگرد','Student time',moment(p['start'],p['zone']) if p.get('zone') else ('ثبت نشده' if fa else 'Not recorded'))]
    elif job['kind']=='cancel':
        lines=[label('رزرو','Booking',p['booking']),label('شاگرد','Student ID',p['student']),label('طرف لغوکننده','Cancelled by',({'teacher':'مدرس','student':'شاگرد'}[p['actor']] if fa else p['actor'])),label('زمان مدرس','Teacher time',moment(p['start'],'Asia/Tehran'))]
    else:
        lines=[label('سفارش','Order',p['order']),label('مبلغ','Amount',p['amount']+' '+p['currency']),label('وضعیت','Status','تأیید شده' if fa else 'Confirmed'),label('درگاه','Provider',({'crypto-tron':'USDT TRON TRC20','crypto-bsc':'Binance-Peg USDT BSC BEP20','paypal':'PayPal (sandbox)'}.get(p['provider'],p['provider']))),label('شناسه تراکنش','Transaction reference',p['reference'])]
    return subject,'\n'.join(lines),u.email

def student_receipt_message(job,u):
    p=json.loads(job['payload'])
    fa=p.get('lang')=='fa'
    subject='Masi English — '+('پرداخت و رزرو تأیید شد' if fa else 'Payment and bookings confirmed')
    def label(a,b,v): return (a if fa else b)+': '+str(v)
    def moment(stamp,zone):
        return datetime.fromtimestamp(int(stamp),timezone.utc).astimezone(ZoneInfo(zone)).isoformat(timespec='minutes')+' ('+zone+')'
    lines=[
        label('سفارش','Order',p['order']),
        label('مبلغ پرداخت‌شده','Amount received',str(p['amount'])+' '+p['currency']),
        label('شبکه','Network','TRON TRC20' if p['network']=='tron' else 'BNB Smart Chain BEP20'),
        label('شناسه تراکنش','Transaction ID',p['txid']),
        label('وضعیت','Status','تأیید و رزرو قطعی شد' if fa else 'Verified; bookings confirmed'),
    ]
    for item in p.get('bookings',[]):
        lines.append(label('رزرو','Booking',item['id'])+' · '+str(item['duration'])+' min · '+moment(item['start'],p['zone']))
    return subject,'\\n'.join(lines),u.email

def run(s,limit=50):
    if not mail_transport.ready():
        return {}
    counts={}
    for auth in (True,False):
        for _ in range(limit):
            job=claim(s,auth)
            if not job: break
            try:
                if job['kind']=='student_receipt':
                    p=json.loads(job['payload'])
                    u=get_user_model().objects.filter(pk=p.get('student'),is_active=True,is_staff=False).first()
                    if auth or not u or not mail_queue.verified(u):
                        state,error='skipped','student_email_unverified_or_unavailable'
                    else:
                        state,error=mail_transport.send(*student_receipt_message(job,u))
                else:
                    cfg=config()
                    u=recipient(cfg)
                    since=cfg['enabled'].get(job['kind']) if cfg else None
                    if not u or not since or job['created']<since:
                        state,error='skipped','recipient_or_switch_unavailable'
                    else:
                        state,error=mail_transport.send(*message(job,cfg,u))
            except Exception:
                state,error='uncertain','worker_interrupted'
            state=finish(s,auth,job,state,error)
            counts[state]=counts.get(state,0)+1
    return counts

def status(s,u):
    cfg=config()
    target=recipient(cfg)
    counts={}
    latest=None
    for auth in (True,False):
        with cursor(s,auth) as c:
            for kind,state,n in execute(c,auth,"SELECT kind,state,COUNT(*) FROM admin_events GROUP BY kind,state").fetchall():
                counts[kind+':'+state]=counts.get(kind+':'+state,0)+n
            error=execute(c,auth,"SELECT stamp,error FROM admin_events WHERE error<>'' AND state IN ('failed','pending','uncertain') ORDER BY stamp DESC LIMIT 1").fetchone()
            if error and (not latest or error[0]>latest[0]):latest=error
    return {'recipient':bool(target and target.pk==u.pk),'email':u.email,'verified':mail_queue.verified(u),'enabled':{k:bool(cfg and cfg['enabled'].get(k)) for k in admin_events.KINDS},'smtp_ready':mail_transport.ready(),'queue':counts,'last_error':latest[1] if latest else ''}
