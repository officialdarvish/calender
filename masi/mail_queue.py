"""Durable auth outbox in the existing auth DB, drained by notify_tick.

Only keyed digests, event IDs and user IDs persist. The verification code and
Django reset token are generated in the worker, never stored in recoverable form.
"""
import secrets
import time
from urllib.parse import urlencode
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.db import connection, transaction
from django.utils.crypto import salted_hmac, constant_time_compare
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from .extras import LANGS
from .mail_copy import copy
from . import mail_transport, admin_events, rose_letter

MAX_ATTEMPTS = 4
BACKOFF = (60, 300, 900)
DDL = (
"""CREATE TABLE IF NOT EXISTS masi_auth_mail (
 id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, fingerprint TEXT NOT NULL,
 lang TEXT NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
 due INTEGER NOT NULL, expires INTEGER NOT NULL, stamp INTEGER NOT NULL, error TEXT NOT NULL DEFAULT '')""",
"""CREATE INDEX IF NOT EXISTS masi_auth_mail_due ON masi_auth_mail(state,due)""",
"""CREATE TABLE IF NOT EXISTS masi_verification (
 user_id INTEGER PRIMARY KEY, event TEXT NOT NULL, purpose TEXT NOT NULL,
 digest TEXT NOT NULL, expires INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0)""",
"""CREATE TABLE IF NOT EXISTS masi_verified_address (
 user_id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL, stamp INTEGER NOT NULL)""",
"""CREATE TABLE IF NOT EXISTS masi_mail_preference (
 user_id INTEGER PRIMARY KEY, lang TEXT NOT NULL, enabled INTEGER NOT NULL,
 consent TEXT NOT NULL, stamp INTEGER NOT NULL)""",
)

def now():
    return int(time.time())

def language(lang):
    return lang if isinstance(lang, str) and lang in LANGS else "en"

def initialize():
    with connection.cursor() as c:
        for ddl in DDL:
            c.execute(ddl)
        for ddl in admin_events.DDL.split(';'):
            if ddl.strip(): c.execute(ddl)

def digest(salt, value):
    return salted_hmac("masi.mail."+salt, str(value), algorithm="sha256").hexdigest()

def address(u):
    return digest("address", str(u.pk)+":"+u.email.lower())

def fingerprint(u):
    return digest("auth-state", str(u.pk)+":"+u.email.lower()+":"+u.password)

def verified(u):
    initialize()
    with connection.cursor() as c:
        c.execute("SELECT fingerprint FROM masi_verified_address WHERE user_id=%s", [u.pk])
        row = c.fetchone()
    return bool(row and u.email and constant_time_compare(row[0], address(u)))

def issue(u, kind, lang):
    if kind not in ("register", "confirm", "reset"):
        raise ValueError("invalid mail event")
    initialize()
    stamp, event = now(), secrets.token_hex(24)
    with transaction.atomic(), connection.cursor() as c:
        # First write serializes issuance and verification on SQLite.
        c.execute("UPDATE masi_auth_mail SET state='skipped',error='superseded',stamp=%s WHERE user_id=%s AND kind=%s AND state IN ('pending','claimed')", [stamp,u.pk,kind])
        if kind != "reset":
            c.execute("""INSERT INTO masi_verification VALUES (%s,%s,%s,'',0,0)
                ON CONFLICT(user_id) DO UPDATE SET event=excluded.event,purpose=excluded.purpose,digest='',expires=0,attempts=0""",[u.pk,event,kind])
        c.execute("""INSERT INTO masi_auth_mail(id,user_id,kind,fingerprint,lang,state,due,expires,stamp)
                     VALUES (%s,%s,%s,%s,%s,'pending',%s,%s,%s)""",
                  [event,u.pk,kind,fingerprint(u),language(lang),stamp,stamp+1800,stamp])
    return event

def resume_registration(email, lang):
    """Retry a genuine pending signup. Never re-enable a disabled account."""
    initialize()
    with transaction.atomic(), connection.cursor() as c:
        # Acquire the auth DB write lock before inspecting the current event or account.
        c.execute("UPDATE masi_verification SET expires=expires WHERE 1=0")
        u=get_user_model().objects.filter(username=email,email=email,is_staff=False,is_superuser=False,is_active=False).first()
        if not u or verified(u):
            return
        c.execute("""SELECT 1 FROM masi_verification WHERE user_id=%s AND purpose='register'""", [u.pk])
        if not c.fetchone():
            return
        c.execute("""SELECT state,expires FROM masi_auth_mail WHERE id=
            (SELECT event FROM masi_verification WHERE user_id=%s AND purpose='register')""", [u.pk])
        row=c.fetchone()
        # Do not let a page retry starve an unsent job or interrupt SMTP sending.
        if row and row[1]>=now() and row[0] in ('pending','claimed'):
            return
        issue(u,"register",lang)

def verify(u, code, purpose, *, password=None):
    if purpose=="register" and not isinstance(password,str):
        return False
    if not isinstance(code,str) or len(code)!=8 or not code.isascii() or not code.isdigit():
        return False
    initialize()
    with transaction.atomic(), connection.cursor() as c:
        # Count every syntactically valid attempt, including a wrong code.
        c.execute("""UPDATE masi_verification SET attempts=attempts+1
             WHERE user_id=%s AND purpose=%s AND digest<>'' AND expires>=%s AND attempts<5""",
                  [u.pk,purpose,now()])
        if c.rowcount!=1:
            return False
        c.execute("SELECT event,digest FROM masi_verification WHERE user_id=%s",[u.pk])
        event,stored=c.fetchone()
        fresh=get_user_model().objects.filter(pk=u.pk,email=u.email).first()
        if not fresh or (purpose=="register" and (fresh.is_staff or fresh.is_superuser or fresh.is_active or verified(fresh))) or (purpose=="confirm" and not fresh.is_active):
            return False
        if not constant_time_compare(stored,digest("code",event+":"+address(fresh)+":"+code)):
            return False
        c.execute("UPDATE masi_verification SET digest='',expires=0 WHERE user_id=%s",[u.pk])
        if purpose=="register":
            # Retire any legacy password set before proof, in the same commit as activation.
            fresh.set_password(password)
            if get_user_model().objects.filter(pk=u.pk,is_staff=False,is_superuser=False,is_active=False,email=u.email).update(is_active=True,password=fresh.password)!=1:
                return False
        c.execute("""INSERT INTO masi_verified_address VALUES (%s,%s,%s)
          ON CONFLICT(user_id) DO UPDATE SET fingerprint=excluded.fingerprint,stamp=excluded.stamp""",[u.pk,address(fresh),now()])
        return True

def preference(u):
    initialize()
    with connection.cursor() as c:
        c.execute("SELECT lang,enabled,consent FROM masi_mail_preference WHERE user_id=%s",[u.pk])
        row=c.fetchone()
    return {"lang":row[0] if row else ("fa" if u.is_staff else "en"),
            "enabled":bool(row and row[1] and row[2]),"consent":row[2] if row else "",
            "verified":verified(u)}

def set_preference(u, lang, enabled):
    if type(enabled) is not bool or not isinstance(lang,str) or lang not in LANGS:
        raise ValueError("invalid preference")
    # New consent ID on every transition to enabled, never resurrect queued mail.
    initialize()
    with transaction.atomic(), connection.cursor() as c:
        c.execute("""INSERT OR IGNORE INTO masi_mail_preference VALUES (%s,%s,0,'',%s)""",[u.pk,lang,now()])
        c.execute("SELECT enabled,consent FROM masi_mail_preference WHERE user_id=%s",[u.pk])
        old,consent=c.fetchone()
        consent=(consent if old and consent else secrets.token_hex(16)) if enabled else ""
        c.execute("UPDATE masi_mail_preference SET lang=%s,enabled=%s,consent=%s,stamp=%s WHERE user_id=%s",[lang,int(enabled),consent,now(),u.pk])
    return preference(u)

def target(u):
    if not u or not u.is_active or not u.email:
        return None
    pref=preference(u)
    if not (pref["enabled"] and pref["verified"]):
        return None
    return {"user_id":u.pk,"address":address(u),"consent":pref["consent"],"lang":pref["lang"]}

def claim():
    initialize()
    stamp=now()
    with transaction.atomic(),connection.cursor() as c:
        c.execute("UPDATE masi_auth_mail SET state='uncertain',error='worker_interrupted',stamp=%s WHERE state='claimed' AND stamp<%s",[stamp,stamp-1800])
        c.execute("UPDATE masi_auth_mail SET state='skipped',error='expired',stamp=%s WHERE state='pending' AND expires<%s",[stamp,stamp])
        c.execute("""UPDATE masi_auth_mail SET state='claimed',attempts=attempts+1,stamp=%s
             WHERE id=(SELECT id FROM masi_auth_mail WHERE state='pending' AND due<=%s ORDER BY due,id LIMIT 1)
             RETURNING id,user_id,kind,fingerprint,lang,attempts,expires""",[stamp,stamp])
        row=c.fetchone()
    return dict(zip(("id","user_id","kind","fingerprint","lang","attempts","expires"),row)) if row else None

def prepare(job):
    u=get_user_model().objects.filter(pk=job["user_id"]).first()
    if not u or not u.email or not constant_time_compare(job["fingerprint"],fingerprint(u)):
        return None
    kind=job["kind"]
    if (kind=="register" and (u.is_active or u.is_staff)) or (kind=="confirm" and not u.is_active) or (kind=="reset" and (not u.is_active or u.is_staff)):
        return None
    texts=copy(job["lang"])
    if kind=="reset":
        token=urlsafe_base64_encode(force_bytes(u.pk))+":"+default_token_generator.make_token(u)
        # Fragment is not transmitted in HTTP requests or access logs.
        link="https://"+settings.PUBLIC_HOST+"/login?"+urlencode({"lang":job["lang"],"mode":"resetcode"})+"#"+urlencode({"reset":token})
        return "Masi English — "+texts[2],texts[3]+"\n\n"+link,u.email
    code=f"{secrets.randbelow(100_000_000):08d}"
    with transaction.atomic(),connection.cursor() as c:
        c.execute("""UPDATE masi_verification SET digest=%s,expires=%s
          WHERE user_id=%s AND event=%s AND purpose=%s AND attempts<5
          AND EXISTS (SELECT 1 FROM masi_auth_mail WHERE id=%s AND state='claimed')""",
          [digest("code",job["id"]+":"+address(u)+":"+code),now()+900,u.pk,job["id"],kind,job["id"]])
        if c.rowcount!=1:
            return None
    if kind=="register":
        return rose_letter.prepare(job["lang"], code, u.email)
    return "Masi English — "+texts[0],texts[1]+"\n\n"+code,u.email

def outcome(attempts, state, error, stamp):
    if state=="retry":
        if attempts>=MAX_ATTEMPTS:
            return "failed","retry_limit",stamp
        return "pending",error,stamp+BACKOFF[attempts-1]
    return state,error,stamp

def finish(job,state,error):
    stamp=now()
    state,error,due=outcome(job["attempts"],state,error,stamp)
    with transaction.atomic(),connection.cursor() as c:
        c.execute("""UPDATE masi_auth_mail SET state=%s,error=%s,due=%s,stamp=%s WHERE id=%s AND state='claimed'""",
                  [state,error,due,stamp,job["id"]])
    return state

def run(limit=50):
    if not mail_transport.ready():
        return {}
    counts={}
    for _ in range(limit):
        job=claim()
        if not job:
            break
        try:
            message=prepare(job)
            state,error=mail_transport.send(*message) if message else ("skipped","stale_event")
        except Exception:
            state,error="uncertain","worker_interrupted"
        state=finish(job,state,error)
        counts[state]=counts.get(state,0)+1
    return counts

def status():
    initialize()
    with connection.cursor() as c:
        c.execute("SELECT kind,state,error,COUNT(*) FROM masi_auth_mail GROUP BY kind,state,error")
        rows=[dict(zip(("event","state","reason","count"),r)) for r in c.fetchall()]
    transport=mail_transport.summary()
    configuration=("active" if transport["configured"] else "invalid_panel_profile" if transport["source"]=="invalid"
                   else settings.SMTP_CONFIG_ERROR if settings.SMTP_REQUESTED else "disabled")
    return {"smtp_enabled":transport["configured"],"configuration":configuration,"auth":rows}

def account_event(u):
    """Call inside the account creation transaction, not on resend or verify."""
    initialize()
    with connection.cursor() as c:
        admin_events.enqueue(c,'account:'+str(u.pk),'account',{'id':u.pk,'name':u.first_name,'email':u.email,'verified':False},django=True)
