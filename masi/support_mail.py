"""Opt-in support reply notifications; never email ticket content."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils.crypto import constant_time_compare
from . import mail_queue, mail_transport

DDL = """
CREATE TABLE IF NOT EXISTS support_mail_consent(
 ticket_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, address TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS support_mail_jobs(
 message_id INTEGER PRIMARY KEY, ticket_id TEXT NOT NULL, state TEXT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0, stamp INTEGER NOT NULL DEFAULT 0);
"""

COPY = {
 'en':('New support reply','Open the support window to read your reply.'),
 'fa':('پاسخ جدید پشتیبانی','برای خواندن پاسخ، پنجره پشتیبانی را باز کنید.'),
 'ar':('رد جديد من الدعم','افتح نافذة الدعم لقراءة الرد.'),
 'zh':('客服有新回复','请打开客服窗口查看回复。'),
 'tr':('Yeni destek yanıtı','Yanıtınızı okumak için destek penceresini açın.'),
 'ru':('Новый ответ поддержки','Откройте окно поддержки, чтобы прочитать ответ.'),
 'uk':('Нова відповідь підтримки','Відкрийте вікно підтримки, щоб прочитати відповідь.'),
}

def consent(user):
    if user.is_authenticated and user.is_active and not user.is_staff and user.email and mail_queue.verified(user):
        return user.pk, mail_queue.address(user)
    return None

def claim(schedule):
    now=mail_queue.now()
    with schedule.write() as db:
        db.execute("""UPDATE support_mail_jobs SET state='uncertain'
                      WHERE state='claimed' AND stamp<?""",(now-1800,))
        db.execute("""INSERT OR IGNORE INTO support_mail_jobs(message_id,ticket_id,state,due)
           SELECT MAX(m.id),m.ticket_id,'pending',? FROM support_messages m
           JOIN support_mail_consent c ON c.ticket_id=m.ticket_id
           LEFT JOIN support_seen seen ON seen.ticket_id=m.ticket_id
           WHERE m.role='staff' AND m.id>COALESCE(seen.message_id,0)
             AND m.created BETWEEN ? AND ?
             AND NOT EXISTS (SELECT 1 FROM support_mail_jobs previous
                    WHERE previous.ticket_id=m.ticket_id AND previous.message_id>COALESCE(seen.message_id,0))
           GROUP BY m.ticket_id""",(now,now-43200,now-60))
        row=db.execute("""SELECT job.message_id,job.ticket_id,job.attempts,c.user_id,c.address,t.locale,
                 COALESCE(seen.message_id,0) AS seen
          FROM support_mail_jobs job JOIN support_mail_consent c ON c.ticket_id=job.ticket_id
          JOIN support_tickets t ON t.id=job.ticket_id
          LEFT JOIN support_seen seen ON seen.ticket_id=job.ticket_id
          WHERE job.state='pending' AND job.due<=? ORDER BY job.message_id LIMIT 1""",(now,)).fetchone()
        if not row:
            return None
        job=dict(row);job['attempts']+=1
        db.execute("UPDATE support_mail_jobs SET state='claimed',attempts=?,stamp=? WHERE message_id=?",
                   (job['attempts'],now,job['message_id']))
        return job

def run(schedule):
    if not mail_transport.notifications_ready():
        return
    for _ in range(10):
        job=claim(schedule)
        if not job:
            break
        user=get_user_model().objects.filter(pk=job['user_id'],is_active=True,is_staff=False).first()
        dest=consent(user) if user else None
        if not dest or not constant_time_compare(dest[1],job['address']) or job['seen']>=job['message_id']:
            state,error='skipped','recipient_or_read_state'
        else:
            lang=job['locale'] if job['locale'] in COPY else 'en'
            subject,body=COPY[lang]
            state,error=mail_transport.send('Masi English: '+subject,
                body+'\n\nhttps://'+settings.PUBLIC_HOST+'/'+lang+'/',user.email)
        now=mail_queue.now()
        state,_,due=mail_queue.outcome(job['attempts'],state,error,now)
        with schedule.write() as db:
            db.execute("UPDATE support_mail_jobs SET state=?,due=?,stamp=? WHERE message_id=? AND state='claimed'",
                       (state,due,now,job['message_id']))
