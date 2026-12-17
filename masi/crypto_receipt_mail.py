"""Durable student receipts use the existing SMTP worker and retry policy."""
import json
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils.crypto import constant_time_compare
from . import mail_queue,mail_transport

SUBJECT={'fa':'پرداخت و رزرو تأیید شد','en':'Payment and booking confirmed','zh':'付款和预约已确认','tr':'Ödeme ve rezervasyon onaylandı','ru':'Оплата и бронирование подтверждены','uk':'Оплату та бронювання підтверджено','ar':'تم تأكيد الدفع والحجز'}
PACKAGE_SUBJECT={'fa':'پرداخت و پکیج تأیید شد','en':'Payment and package confirmed','zh':'付款和套餐已确认','tr':'Ödeme ve paket onaylandı','ru':'Оплата и пакет подтверждены','uk':'Оплату та пакет підтверджено','ar':'تم تأكيد الدفع والباقة'}
def message(job):
    u=get_user_model().objects.filter(pk=job['user_id'],is_active=True,is_staff=False).first()
    if not u or not mail_queue.verified(u) or not constant_time_compare(mail_queue.address(u),job['fingerprint']):
        return None
    p=json.loads(job['payload']);lang=job['lang']
    heading=(PACKAGE_SUBJECT if p.get('package') else SUBJECT).get(lang,PACKAGE_SUBJECT['en'] if p.get('package') else SUBJECT['en'])
    lines=[heading,p['order'],p['amount']+' USDT · '+p['network'].upper(),p['txid']]
    for lesson in p['lessons']:
        local=datetime.fromtimestamp(lesson['start'],timezone.utc).astimezone(ZoneInfo(p['zone']))
        teacher=local.astimezone(ZoneInfo('Asia/Tehran'))
        lines.append(str(lesson['booking_id'])+' · '+str(lesson['duration'])+' min · '+local.isoformat(timespec='minutes')+' ('+p['zone']+') · '+teacher.isoformat(timespec='minutes')+' (Asia/Tehran)')
    if p.get('package'):
        from .packages import POLICY_TEXT
        pkg=p['package']; lines.append(str(pkg['count'])+' × '+str(pkg['duration'])+' min · '+str(pkg['remaining'])+' remaining')
        lines.append(POLICY_TEXT)
    lines.append('https://'+settings.PUBLIC_HOST+'/classes?lang='+lang)
    return 'Masi English — '+heading,'\n\n'.join(lines),u.email

def run(s,limit=25):
    if not mail_transport.ready(): return
    for _ in range(limit):
        stamp=mail_queue.now()
        with s.write() as db:
            db.execute("UPDATE crypto_receipts SET state='uncertain',error='worker_interrupted' WHERE state='claimed' AND stamp<?",(stamp-1800,))
            row=db.execute("""UPDATE crypto_receipts SET state='claimed',attempts=attempts+1,stamp=?
                WHERE order_id=(SELECT order_id FROM crypto_receipts WHERE state='pending' AND due<=? ORDER BY due,order_id LIMIT 1)
                RETURNING *""",(stamp,stamp)).fetchone()
        if not row: break
        job=dict(row)
        try:
            msg=message(job)
            state,error=mail_transport.send(*msg) if msg else ('skipped','recipient_changed_or_unverified')
        except Exception:
            state,error='uncertain','worker_interrupted'
        stamp=mail_queue.now();state,error,due=mail_queue.outcome(job['attempts'],state,error,stamp)
        with s.write() as db:
            db.execute("UPDATE crypto_receipts SET state=?,error=?,due=?,stamp=? WHERE order_id=? AND state='claimed'",(state,error,due,stamp,job['order_id']))
