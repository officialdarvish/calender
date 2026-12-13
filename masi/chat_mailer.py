"""Explicitly enabled separate conversation summaries; no raw message text in mail."""
import json
import os
import sys
from datetime import datetime,timezone
from .lifecycle import LifecycleSchedule
from .chat import initialize, claim_mail, finish_mail

def run(s,send=False):
    initialize(s)
    if not send:
        with s.connect() as db:
            return {'mode':'dry-run','pending':db.execute("SELECT COUNT(*) FROM chat_mail WHERE state='pending'").fetchone()[0]}
    if os.environ.get('MASI_NOTIFICATIONS_ENABLED')!='1' or os.environ.get('MASI_SMTP_ENABLED')!='1' or not os.environ.get('MASI_SMTP_HOST') or not os.environ.get('MASI_TEACHER_EMAIL'):
        raise RuntimeError('mail disabled or not configured')
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.core.mail import send_mail
    teacher=get_user_model().objects.filter(email__iexact=os.environ['MASI_TEACHER_EMAIL'],is_active=True,is_staff=True).first()
    if not teacher:
        raise RuntimeError('teacher email not configured')
    counts={'sent':0,'skipped':0,'uncertain':0}
    for _ in range(50):
        job=claim_mail(s)
        if not job:
            break
        student=get_user_model().objects.filter(pk=job['student'],is_active=True,is_staff=False).first()
        dest=student if job['recipient']=='student' else teacher
        result='skipped'
        if student and dest and dest.email:
            # Counts of explicitly selected topics are safe to summarize without guessing.
            lo=datetime.fromtimestamp(job['from'],timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
            hi=datetime.fromtimestamp(job['to'],timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
            host=settings.PUBLIC_HOST if job['recipient']=='student' else settings.PANEL_HOST
            lines=['Masi English — Conversation summary',f'Student: {student.first_name or student.username}',f'Teacher: {teacher.first_name or teacher.username}',f'{lo} – {hi}']
            lines += [f"{r['sender']} · {r['topic']}: {r['count']}" for r in job['topics']]
            if job['agreement']:
                lines += ['','Mutually approved agreement / جمع‌بندی تأییدشده:',job['agreement']['summary'],
                          'Next step / قدم بعدی:',job['agreement']['next_step']]
            lines += [f'History (sign in): https://{host}/chat']
            try:
                result='sent' if send_mail('Masi English — Conversation summary','\n'.join(lines),settings.DEFAULT_FROM_EMAIL,[dest.email],fail_silently=False)==1 else 'uncertain'
            except Exception:
                result='uncertain'
        finish_mail(s,job['id'],job['recipient'],result)
        counts[result]+=1
    return counts

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--send',action='store_true')
    args=parser.parse_args()
    os.environ.setdefault('DJANGO_SETTINGS_MODULE','masi.settings')
    import django
    django.setup()
    from django.conf import settings
    try:
        print(json.dumps(run(LifecycleSchedule(settings.SCHEDULE_DB),send=args.send)))
    except Exception:
        print('Chat mail run failed; check protected settings.',file=sys.stderr)
        raise SystemExit(1)
