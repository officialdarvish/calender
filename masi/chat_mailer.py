"""Delivery of existing transactional chat-close outbox, with recipient consent."""
import os
import json
from urllib.parse import urlencode
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils.crypto import constant_time_compare
from .lifecycle import LifecycleSchedule
from .chat import initialize, TOPICS
from . import mail_queue, mail_transport
from .mail_copy import copy

def configured_teacher():
    address=os.environ.get("MASI_TEACHER_EMAIL","").strip()
    if not address:
        return None
    users=list(get_user_model().objects.filter(email__iexact=address,is_active=True,is_staff=True)[:2])
    return users[0] if len(users)==1 else None

def claim(s):
    stamp=mail_queue.now()
    initialize(s)
    with s.write() as db:
        # Historical entries have no recorded recipient consent. Never replay them.
        db.execute("""UPDATE chat_mail SET state='skipped' WHERE state='pending' AND NOT EXISTS
                   (SELECT 1 FROM chat_mail_target t WHERE t.batch_id=chat_mail.batch_id AND t.recipient=chat_mail.recipient)""")
        db.execute("""UPDATE chat_mail SET state='uncertain' WHERE state='claimed' AND EXISTS
                   (SELECT 1 FROM chat_mail_target t WHERE t.batch_id=chat_mail.batch_id AND t.recipient=chat_mail.recipient AND t.stamp<?)""",(stamp-1800,))
        row=db.execute("""SELECT b.id,b.student,b.first_id,b.last_id,m.recipient,t.user_id,t.address,t.consent,t.lang,t.attempts
          FROM chat_mail m JOIN chat_batches b ON b.id=m.batch_id JOIN chat_mail_target t ON t.batch_id=m.batch_id AND t.recipient=m.recipient
          WHERE m.state='pending' AND t.due<=? ORDER BY b.id,m.recipient LIMIT 1""",(stamp,)).fetchone()
        if not row:
            return None
        job=dict(row)
        job["attempts"]+=1
        db.execute("UPDATE chat_mail SET state='claimed' WHERE batch_id=? AND recipient=?",(row["id"],row["recipient"]))
        db.execute("UPDATE chat_mail_target SET attempts=?,stamp=? WHERE batch_id=? AND recipient=?",(job["attempts"],stamp,row["id"],row["recipient"]))
        # Only structured allowlisted topic names. Even approved free text stays inside the site.
        approved=db.execute("SELECT 1 FROM chat_agreements WHERE batch_id=? AND student=?",(row["id"],row["student"])).fetchone()
        job["topics"]=[r[0] for r in db.execute("SELECT DISTINCT topic FROM chat_messages WHERE student=? AND id BETWEEN ? AND ?",(row["student"],row["first_id"],row["last_id"])) if r[0] in TOPICS] if approved else []
        return job

def finish(s,job,state,error):
    stamp=mail_queue.now()
    state,error,due=mail_queue.outcome(job["attempts"],state,error,stamp)
    # Legacy queue enum stays intact; precise SMTP outcome lives in its companion ledger.
    legacy={"accepted":"sent","failed":"skipped"}.get(state,state)
    with s.write() as db:
        if db.execute("UPDATE chat_mail SET state=? WHERE batch_id=? AND recipient=? AND state='claimed'",(legacy,job["id"],job["recipient"])).rowcount:
            db.execute("UPDATE chat_mail_target SET due=?,stamp=?,error=? WHERE batch_id=? AND recipient=?",
                       (due,stamp,error,job["id"],job["recipient"]))
    return state

def prepare(job):
    dest=get_user_model().objects.filter(pk=job["user_id"],is_active=True,is_staff=(job["recipient"]=="teacher")).first()
    if not dest:
        return None
    if job["recipient"]=="teacher":
        teacher=configured_teacher()
        if not teacher or teacher.pk!=dest.pk:
            return None
    elif str(dest.pk)!=job["student"]:
        return None
    target=mail_queue.target(dest)
    if not target or not constant_time_compare(target["address"],job["address"]) or not constant_time_compare(target["consent"],job["consent"]):
        return None
    texts=copy(job["lang"])
    host=settings.PANEL_HOST if job["recipient"]=="teacher" else settings.PUBLIC_HOST
    params={"lang":job["lang"]}
    if job["recipient"]=="teacher":
        params["student"]=job["student"]
    lines=[texts[5]]
    if job["topics"]:
        lines += ["",texts[7]]+["- "+texts[8][TOPICS.index(t)] for t in TOPICS if t in job["topics"]]
    lines += ["",texts[6],"https://"+host+"/chat?"+urlencode(params)]
    return "Masi English — "+texts[4],"\n".join(lines),dest.email

def status(s):
    initialize(s)
    with s.connect() as db:
        rows=db.execute("""SELECT CASE WHEN m.state='sent' THEN 'accepted'
          WHEN m.state='skipped' AND t.error IN ('smtp_rejected','tls_certificate','smtp_protocol','transport_configuration','retry_limit') THEN 'failed'
          ELSE m.state END AS state, COALESCE(t.error,'no_recorded_consent') AS reason,COUNT(*) AS count
          FROM chat_mail m LEFT JOIN chat_mail_target t ON t.batch_id=m.batch_id AND t.recipient=m.recipient GROUP BY 1,2""")
        return [dict(r) for r in rows]

def run(s,send=False):
    if not send:
        return {"mode":"dry-run","queue":status(s)}
    if os.environ.get("MASI_NOTIFICATIONS_ENABLED")!="1" or not mail_transport.ready():
        return {}
    counts={}
    for _ in range(50):
        job=claim(s)
        if not job:
            break
        try:
            message=prepare(job)
            state,error=mail_transport.send(*message) if message else ("skipped","recipient_or_consent_changed")
        except Exception:
            state,error="uncertain","worker_interrupted"
        state=finish(s,job,state,error)
        counts[state]=counts.get(state,0)+1
    return counts

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--send",action="store_true")
    args=parser.parse_args()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE","masi.settings")
    import django
    django.setup()
    try:
        print(json.dumps(run(LifecycleSchedule(settings.SCHEDULE_DB),send=args.send)))
    except Exception:
        raise SystemExit("Chat mail worker failed; consult protected status.")
