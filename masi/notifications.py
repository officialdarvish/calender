"""Durable notification delivery. Dry run by default; ambiguous delivery is never auto-retried."""
import json
import os
import re
import sys
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from .lifecycle import LifecycleSchedule
from .extras import metadata
from .scheduling import TEHRAN, display

DDL="""
CREATE TABLE IF NOT EXISTS deliveries(
 job_id INTEGER PRIMARY KEY REFERENCES jobs(id), state TEXT NOT NULL
 CHECK(state IN ('claimed','sent','uncertain','skipped')),
 stamp INTEGER NOT NULL);
"""

def initialize(s):
    with s.connect() as db:
        db.executescript(DDL)

def candidates(db,kind,clock):
    return db.execute("""SELECT j.*,b.student,b.start,b.duration FROM jobs j
        JOIN bookings b ON b.id=j.booking_id
        JOIN booking_revisions r ON r.booking_id=b.id AND r.revision=j.revision
        LEFT JOIN deliveries d ON d.job_id=j.id
        WHERE j.kind=? AND j.state='pending' AND b.cancelled=0
        AND j.due<=? AND b.start>? AND d.job_id IS NULL ORDER BY j.due,j.id""",
        (kind,clock,clock))

def preview(s,kind,*,now=None):
    if kind not in ('reminder','telegram'):
        raise ValueError('invalid kind')
    initialize(s)
    with s.connect() as db:
        return len(candidates(db,kind,s._now(now)).fetchall())

def claim(s,kind,*,now=None):
    if kind not in ('reminder','telegram'):
        raise ValueError('invalid kind')
    initialize(s)
    clock=int(s._now(now))
    with s.write() as db:
        row=candidates(db,kind,clock).fetchone()
        if not row:
            return None
        job=dict(row)
        job.update(metadata(db,job['booking_id']))
        db.execute("INSERT INTO deliveries VALUES(?,?,?)",(job['id'],'claimed',clock))
        return job

def valid(s,job,*,now=None):
    with s.connect() as db:
        return bool(db.execute("""SELECT 1 FROM jobs j JOIN bookings b ON b.id=j.booking_id
          JOIN booking_revisions r ON r.booking_id=b.id AND r.revision=j.revision
          WHERE j.id=? AND j.state='pending' AND b.cancelled=0 AND b.start>?""",
          (job['id'],s._now(now))).fetchone())

def finish(s,job_id,state,*,now=None):
    if state not in ('sent','uncertain','skipped'):
        raise ValueError('invalid outcome')
    with s.write() as db:
        updated=db.execute("UPDATE deliveries SET state=?,stamp=? WHERE job_id=? AND state='claimed'",
                           (state,int(s._now(now)),job_id)).rowcount
        if not updated:
            raise RuntimeError('delivery not claimed')
        if state=='sent':
            db.execute("UPDATE jobs SET state='done' WHERE id=? AND state='pending'",(job_id,))

REMINDER={
 'fa':('یادآوری کلاس انگلیسی','زمان کلاس','مدت (دقیقه)','کلاس‌های من'),
 'en':('English lesson reminder','Lesson time','Duration (minutes)','My classes'),
 'zh':('英语课程提醒','课程时间','时长（分钟）','我的课程'),
 'tr':('İngilizce ders hatırlatması','Ders saati','Süre (dakika)','Derslerim'),
 'ru':('Напоминание об уроке английского','Время урока','Длительность (минуты)','Мои уроки'),
 'uk':('Нагадування про урок англійської','Час уроку','Тривалість (хвилини)','Мої уроки'),
 'ar':('تذكير بدرس الإنجليزية','وقت الدرس','المدة (دقائق)','دروسي'),
}

def deliver(job):
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.core.mail import send_mail
    user=get_user_model().objects.filter(pk=job['student'],is_active=True,is_staff=False).first()
    if not user:
        return 'skipped'
    if job['kind']=='reminder':
        if not user.email:
            return 'skipped'
        zone=job['zone'] or 'Asia/Tehran'
        lang=job['language'] or 'en'
        subject,when,length,link=REMINDER[lang]
        stamp=display(job['start'],zone).strftime('%Y-%m-%d %H:%M %Z')
        body=f"{when}: {stamp} ({zone})\n{length}: {job['duration']}\n{link}: https://{settings.PUBLIC_HOST}/book#mine"
        if send_mail(subject,body,settings.DEFAULT_FROM_EMAIL,[user.email],fail_silently=False)!=1:
            raise RuntimeError('delivery unconfirmed')
    else:
        token=os.environ['MASI_TELEGRAM_TOKEN']
        chat=os.environ['MASI_TELEGRAM_CHAT_ID']
        if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+',token) or not re.fullmatch(r'-?[0-9]+',chat):
            raise ValueError('invalid Telegram settings')
        stamp=datetime.fromtimestamp(job['start'],timezone.utc).astimezone(TEHRAN).strftime('%Y-%m-%d %H:%M')
        body=f"رزرو کلاس Masi English\nنام: {user.first_name or user.username}\nزمان مدرس: {stamp}\nمدت: {job['duration']} دقیقه\nوضعیت: رزرو قطعی"
        req=Request('https://api.telegram.org/bot'+token+'/sendMessage',data=json.dumps({'chat_id':chat,'text':body}).encode(),headers={'Content-Type':'application/json'},method='POST')
        with urlopen(req,timeout=10) as response:
            if not json.loads(response.read(65536)).get('ok'):
                raise RuntimeError('delivery unconfirmed')
    return 'sent'

def run(s,kind,*,limit=50,send=False):
    if not send:
        return {'pending':preview(s,kind),'sent':0,'mode':'dry-run'}
    # Both operator switch and transport-specific settings are required.
    if os.environ.get('MASI_NOTIFICATIONS_ENABLED')!='1':
        raise RuntimeError('notifications disabled')
    if kind=='reminder' and (os.environ.get('MASI_SMTP_ENABLED')!='1' or not os.environ.get('MASI_SMTP_HOST')):
        raise RuntimeError('SMTP disabled')
    if kind=='telegram' and not (os.environ.get('MASI_TELEGRAM_TOKEN') and os.environ.get('MASI_TELEGRAM_CHAT_ID')):
        raise RuntimeError('Telegram disabled')
    counts={'sent':0,'uncertain':0,'skipped':0}
    for _ in range(limit):
        job=claim(s,kind)
        if not job:
            break
        if not valid(s,job):
            result='skipped'
        else:
            try:
                result=deliver(job)
            except Exception:
                # A timeout can follow successful delivery. Never automatically retry.
                result='uncertain'
        finish(s,job['id'],result)
        counts[result]+=1
    return counts

def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('kind',choices=['reminder','telegram'])
    parser.add_argument('--send',action='store_true')
    args=parser.parse_args()
    os.environ.setdefault('DJANGO_SETTINGS_MODULE','masi.settings')
    import django
    django.setup()
    from django.conf import settings
    try:
        print(json.dumps(run(LifecycleSchedule(settings.SCHEDULE_DB),args.kind,send=args.send)))
    except Exception:
        # Never log transport URLs, tokens or email addresses.
        print('Notification run failed; check protected settings.',file=sys.stderr)
        return 1
    return 0

if __name__=='__main__':
    raise SystemExit(main())
