"""Server API foundation. UI and notification workers are separate milestones."""
import json, os, re, secrets
from decimal import Decimal
from datetime import datetime, date, time, timedelta, timezone
from functools import wraps
from zoneinfo import ZoneInfo
from django.conf import settings
from django.contrib.auth import authenticate, login, logout, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.db import connection, transaction
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.utils.encoding import force_bytes
import hashlib
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError
from django.db.models import Q
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from .lifecycle import LifecycleSchedule
from .scheduling import TEHRAN, Conflict, WindowConflict, display, TRIAL_DURATION
from .pricing import PriceChanged, saved
from .extras import metadata, set_link
from . import orders, mail_queue, mail_transport

def reply(data, status=200):
    response=JsonResponse(data,status=status)
    response["Cache-Control"]="no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response

def fail(code,status):
    return reply({"error":code},status)

def panel(request):
    return request.get_host().split(":")[0].lower()==settings.PANEL_HOST.lower()

def guard(role):
    def decorate(fn):
        @wraps(fn)
        def run(request,*args,**kwargs):
            if panel(request)!=(role=="teacher"):
                return fail("not_found",404)
            u=request.user
            if not u.is_authenticated or not u.is_active:
                return fail("authentication_required",401)
            if bool(u.is_staff)!=(role=="teacher"):
                return fail("forbidden",403)
            try:
                return fn(request,*args,**kwargs)
            except PermissionError:
                return fail("not_found",404)
            except orders.SelectionConflict as exc:
                return reply({'error':str(exc),'index':exc.index,'price':exc.price},409)
            except PriceChanged as exc:
                return reply({'error':'price_changed','price':exc.quote},409)
            except Conflict as exc:
                return fail(str(exc),409)
            except (ValueError,TypeError,KeyError,OverflowError):
                return fail("invalid_request",400)
        return run
    return decorate

def data(request,limit=16384):
    if request.content_type!="application/json" or len(request.body)>limit:
        raise ValueError("invalid body")
    d=json.loads(request.body)
    if not isinstance(d,dict):
        raise ValueError("invalid body")
    return d

def schedule():
    return LifecycleSchedule(settings.SCHEDULE_DB)

def start(value):
    dt=datetime.fromisoformat(value)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timezone required")
    return dt

def student(request):
    return str(request.user.pk)

def mail_allowed(email):
    """SQLite-wide limits shared by workers; no addresses stored in the limiter."""
    clock=int(datetime.now(timezone.utc).timestamp())
    address=mail_queue.digest("rate-limit",email)
    s=schedule()
    with s.write() as db:
        db.execute("CREATE TABLE IF NOT EXISTS mail_limits (bucket TEXT, stamp INTEGER)")
        db.execute("DELETE FROM mail_limits WHERE stamp<?",(clock-3600,))
        if db.execute("SELECT COUNT(*) FROM mail_limits WHERE bucket=? AND stamp>?",(address,clock-60)).fetchone()[0]:
            return False
        if db.execute("SELECT COUNT(*) FROM mail_limits WHERE stamp>?",(clock-60,)).fetchone()[0]>=30:
            return False
        db.execute("INSERT INTO mail_limits VALUES(?,?)",(address,clock))
        return True

@require_GET
def health(request):
    with schedule().connect() as db:
        db.execute("SELECT 1 FROM bookings LIMIT 1").fetchall()
    get_user_model().objects.exists()
    return reply({"status":"ok"})

@require_GET
@never_cache
def csrf(request):
    return reply({"csrf":get_token(request)})

@require_POST
def signin(request):
    try:
        d=data(request)
        if panel(request):
            from .teacher_identity import authenticate_teacher
            u=authenticate_teacher(request,d["email"],d["password"])
        else:
            u=authenticate(request,username=d["email"].strip().lower(),password=d["password"])
    except (ValueError,TypeError,KeyError,AttributeError):
        return fail("invalid_request",400)
    if not u or not u.is_active or bool(u.is_staff)!=panel(request):
        return fail("invalid_credentials",401)
    login(request,u)
    return reply({"role":"teacher" if u.is_staff else "student"})

@require_POST
def signout(request):
    logout(request)
    return reply({"ok":True})

@require_POST
def register(request):
    if panel(request):
        return fail("not_found",404)
    if not mail_transport.ready():
        return fail("registration_temporarily_unavailable",503)
    try:
        d=data(request)
        email=d["email"].strip().lower()
        name=d["name"].strip()
        validate_email(email)
        if len(email)>150 or not name or len(name)>150:
            raise ValueError()
        if not mail_allowed(email):
            return fail("try_again_later",429)
        User=get_user_model()
        u=User(username=email,email=email,first_name=name,is_active=False,is_staff=False)
        # A party who has not proved control of the address cannot choose its password.
        u.set_unusable_password()
        try:
            mail_queue.initialize()
            with transaction.atomic(), connection.cursor() as c:
                # Take SQLite's writer lock before checking existing accounts.
                # A deferred read-to-write upgrade can fail immediately under contention.
                c.execute("UPDATE masi_verification SET expires=expires WHERE 1=0")
                matches=User.objects.filter(Q(username__iexact=email)|Q(email__iexact=email))
                if matches.exists():
                    mail_queue.resume_registration(email,d.get("lang","en"))
                else:
                    u.save(force_insert=True)
                    mail_queue.issue(u,"register",d.get("lang","en"))
                    mail_queue.account_event(u)
        except IntegrityError:
            mail_queue.resume_registration(email,d.get("lang","en"))
    except (ValidationError,ValueError,TypeError,KeyError,AttributeError):
        return fail("invalid_registration",400)
    return reply({"status":"check_email"},202)

@require_POST
def verify(request):
    if panel(request):
        return fail("not_found",404)
    try:
        d=data(request)
        email=d["email"].strip().lower()
        validate_email(email)
        password=d["password"]
        if not isinstance(password,str) or not 1<=len(password)<=256:
            return fail("invalid_password",400)
        User=get_user_model()
        try:
            validate_password(password,User(username=email,email=email))
        except ValidationError:
            return fail("invalid_password",400)
        u=User.objects.filter(username=email,email=email,is_staff=False,is_superuser=False,is_active=False).first()
        ok=bool(u and mail_queue.verify(u,d["token"],"register",password=password))
    except (ValidationError,ValueError,TypeError,KeyError,AttributeError):
        return fail("invalid_token",400)
    return reply({"ok":True}) if ok else fail("invalid_token",400)

def move_target(request, db):
    """Only the authenticated student can exclude their own active booking."""
    target=int(request.GET.get("move_id","0"))
    if target==0:
        return 0
    if target<0 or not request.user.is_authenticated or request.user.is_staff:
        raise PermissionError("booking unavailable")
    row=db.execute("SELECT id FROM bookings WHERE id=? AND student=? AND cancelled=0 AND start>?",
                   (target,student(request),datetime.now(timezone.utc).timestamp())).fetchone()
    if not row:
        raise PermissionError("booking unavailable")
    return target

def day_candidates(day,zone):
    """Enumerate teacher grid on the UTC timeline, preserving student DST folds."""
    begin=datetime.combine(day,time.min,zone).astimezone(timezone.utc)
    end=datetime.combine(day+timedelta(days=1),time.min,zone).astimezone(timezone.utc)
    teacher=begin.astimezone(TEHRAN)
    teacher=teacher.replace(minute=(teacher.minute//30)*30,second=0,microsecond=0)
    a=teacher.astimezone(timezone.utc)-timedelta(hours=1)
    while a<end+timedelta(hours=1):
        local=a.astimezone(zone)
        teacher=a.astimezone(TEHRAN)
        if local.date()==day and teacher.minute in (0,30) and teacher.second==0:
            yield a,local
        a+=timedelta(minutes=30)

def requested_duration_zone(request):
    zone=ZoneInfo(request.GET.get("zone","Asia/Tehran"))
    duration=int(request.GET.get("duration","25"))
    if duration not in (TRIAL_DURATION,25,50):
        raise ValueError("invalid duration")
    return duration,zone

def validate_trial_availability(request, db, duration, target):
    if duration != TRIAL_DURATION:
        return
    if target:
        if not db.execute("""SELECT 1 FROM trial_bookings t JOIN bookings b ON b.id=t.booking_id
                             WHERE b.id=? AND b.duration=?""",(target,duration)).fetchone():
            raise ValueError("invalid trial duration")
        return
    if request.GET.get("trial") != "1":
        raise ValueError("trial preflight required")
    if request.user.is_authenticated:
        from .student_views import student_session
        from .packages import eligible
        if not student_session(request) or not eligible(db,student(request)):
            raise PermissionError("trial unavailable")

@require_GET
def slots(request):
    if panel(request):
        return fail("not_found",404)
    try:
        day=date.fromisoformat(request.GET["day"])
        duration,zone=requested_duration_zone(request)
        s=schedule()
        out=[]
        clock=s._now(None)
        with s.connect() as db:
            db.execute("BEGIN")
            target=move_target(request,db)
            validate_trial_availability(request,db,duration,target)
            for a,local in day_candidates(day,zone):
                status=s._state(db,int(a.timestamp()),duration,clock,target)
                if status in ("free","reserved","short","lead"):
                    out.append({"start":a.isoformat(),"local":local.isoformat(),"status":status})
        return reply({"slots":out,"zone":zone.key,"prices":s.prices()})
    except PermissionError:
        return fail("not_found",404)
    except (ValueError,TypeError,KeyError,OverflowError):
        return fail("invalid_request",400)

@require_GET
def first_available(request):
    if panel(request):
        return fail("not_found",404)
    try:
        duration,zone=requested_duration_zone(request)
        s=schedule()
        clock=s._now(None)
        from . import content
        from .extras import LANGS
        lang=request.GET.get("lang","en")
        if lang not in LANGS:
            raise ValueError("invalid language")
        found=None
        with s.connect() as db:
            db.execute("BEGIN")
            target=move_target(request,db)
            validate_trial_availability(request,db,duration,target)
            for row in db.execute("SELECT start FROM availability WHERE start>=? AND start<? ORDER BY start",(clock,clock+366*86400)):
                stamp=row["start"]
                if s._state(db,stamp,duration,clock,target)=="free":
                    instant=datetime.fromtimestamp(stamp,timezone.utc)
                    found={"day":instant.astimezone(zone).date().isoformat(),"start":instant.isoformat()}
                    break
        return reply({"first":found,"search_days":366,"contacts":content.public_contacts(s,lang)})
    except PermissionError:
        return fail("not_found",404)
    except (ValueError,TypeError,KeyError,OverflowError):
        return fail("invalid_request",400)

@require_GET
def month_days(request):
    if panel(request):
        return fail("not_found",404)
    try:
        first=date.fromisoformat(request.GET["from"])
        last=date.fromisoformat(request.GET["to"])
        if not 0<=(last-first).days<42:
            raise ValueError("invalid range")
        duration,zone=requested_duration_zone(request)
        s=schedule()
        clock=s._now(None)
        today=datetime.fromtimestamp(clock,zone).date()
        result={}
        with s.connect() as db:
            db.execute("BEGIN")
            target=move_target(request,db)
            validate_trial_availability(request,db,duration,target)
            for i in range((last-first).days+1):
                day=first+timedelta(days=i)
                state="past" if day<today else "closed"
                if day>=today:
                    for a,_ in day_candidates(day,zone):
                        status=s._state(db,int(a.timestamp()),duration,clock,target)
                        if status=="free":
                            state="free"
                            break
                        if status=="reserved":
                            state="full"
                        elif status=="lead" and state=="closed":
                            state="lead"
                result[day.isoformat()]=state
        return reply({"days":result})
    except PermissionError:
        return fail("not_found",404)
    except (ValueError,TypeError,KeyError,OverflowError):
        return fail("invalid_request",400)

@require_http_methods(["GET","POST"])
@guard("student")
def bookings(request):
    s=schedule()
    if request.method=="GET":
        rows=s.mine(student(request))
        for row in rows:
            row.pop("student",None)
            row["attendance"]=s.attendance_for(student(request),row["id"])
            row["reminder_due"]=not row["cancelled"] and row["start"]-1800<=s._now(None)<row["start"]
        return reply({"bookings":rows})
    d=data(request)
    if not d.get("move_id"):
        return fail("order_required",409)
    if d.get("move_id"):
        # Paid orders are immutable in value; moving the same duration is allowed.
        with s.connect() as db:
            row=db.execute("""SELECT b.duration FROM bookings b JOIN order_lessons l ON l.booking_id=b.id
                WHERE b.id=? AND b.student=?""",(d["move_id"],student(request))).fetchone()
        if row and row["duration"]!=d["duration"]:
            return fail("order_duration_immutable",409)
    pk=s.reserve(student(request),d["token"],start(d["start"]),d["duration"],move_id=d.get("move_id",0),price_revision=d.get("price_revision",0),student_zone=d.get("zone"),language=d.get("language"))
    return reply({"id":pk},201)

@require_POST
@guard("student")
def cancel(request,pk):
    schedule().cancel(student(request),pk)
    return reply({"ok":True})

@require_POST
@guard("student")
def attendance(request,pk):
    return reply({"answer":schedule().answer(student(request),pk,data(request)["answer"])})

@require_POST
@guard("teacher")
def window(request):
    d=data(request)
    if 'changes' in d:
        if set(d)!={'day','changes'}:
            raise ValueError('invalid window')
        try:
            return reply({'ok':True,'cells':schedule().save_teacher_cells(date.fromisoformat(d['day']),d['changes'])})
        except WindowConflict as exc:
            return reply({'error':'window_conflict','conflicts':exc.conflicts},409)
    if type(d["opened"]) is not bool:
        raise ValueError()
    if "day" in d:
        day=date.fromisoformat(d["day"])
        a,b=d["start_index"],d["end_index"]
        if type(a) is not int or type(b) is not int or not 0<=a<b<=48:
            raise ValueError("invalid window")
        base=datetime.combine(day,time.min,TEHRAN)
        begin,end=base+timedelta(minutes=30*a),base+timedelta(minutes=30*b)
    else:
        begin,end=start(d["start"]),start(d["end"])
    state=schedule().set_teacher_window(begin,end,d["opened"])
    return reply({"ok":True,"state":state})

@require_GET
@guard("teacher")
def teacher_bookings(request):
    s=schedule()
    with s.connect() as db:
        db.execute("BEGIN")
        rows=[dict(r) for r in db.execute("SELECT * FROM bookings ORDER BY start DESC LIMIT 500")]
        for row in rows:
            row["price"]=saved(db,row["id"])
            row.update(metadata(db,row["id"]))
            from . import packages
            package=packages.link(db,row['id'])
            row['package_id']=package['order_id'] if package else None
            trial=db.execute('SELECT answers FROM trial_bookings WHERE booking_id=?',(row['id'],)).fetchone()
            row['trial_answers']=json.loads(trial[0]) if trial else None
    # Presentation metadata only; existing teacher authorization is unchanged.
    student_ids={int(r["student"]) for r in rows if str(r["student"]).isascii() and str(r["student"]).isdigit()}
    names={str(pk):name for pk,name in get_user_model().objects.filter(pk__in=student_ids,is_staff=False).values_list("pk","first_name")}
    for r in rows:
        r["attendance"]=s.attendance_for(r["student"],r["id"])
        r["student_name"]=names.get(str(r["student"]),"")
    return reply({"bookings":rows})

@require_GET
def landing(request):
    from django.http import HttpResponse
    from pathlib import Path
    if not panel(request):
        from .student_views import page
        return page(request,"book")
    from .teacher_login import page
    return page(request)

@require_GET
@guard("teacher")
def teacher_slots(request):
    day=date.fromisoformat(request.GET["day"])
    begin=datetime.combine(day,time.min,TEHRAN)
    s=schedule()
    clock=s._now(None)
    rows=[]
    with s.connect() as db:
        db.execute("BEGIN")
        for i in range(48):
            dt=begin+timedelta(minutes=30*i)
            t=int(dt.timestamp())
            rows.append({"index":i,"time":dt.strftime("%H:%M"),"state":s.teacher_cell_state(db,t,clock),"state25":s._state(db,t,25,clock),"state50":s._state(db,t,50,clock)})
    return reply({"slots":rows})

@require_GET
def public_prices(request):
    if panel(request):
        return fail("not_found",404)
    return reply({"prices":schedule().prices()})

@require_http_methods(["GET","POST"])
@guard("teacher")
def teacher_prices(request):
    s=schedule()
    return reply({"prices":s.prices(teacher=True) if request.method=="GET" else s.set_prices(data(request))})

@require_POST
def resend(request):
    if panel(request):
        return fail("not_found",404)
    if not mail_transport.ready():
        return fail("email_unavailable",503)
    try:
        d=data(request)
        email=d["email"].strip().lower()
        validate_email(email)
        if len(email)>150:
            raise ValueError()
    except (ValidationError,ValueError,TypeError,KeyError,AttributeError):
        return fail("invalid_request",400)
    if not mail_allowed(email):
        return fail("try_again_later",429)
    mail_queue.resume_registration(email,d.get("lang","en"))
    return reply({"status":"check_email"},202)

@require_POST
def forgot(request):
    if panel(request):
        return fail("not_found",404)
    if not mail_transport.ready():
        return fail("email_unavailable",503)
    try:
        d=data(request)
        email=d["email"].strip().lower()
        validate_email(email)
        if len(email)>150:
            raise ValueError()
    except (ValidationError,ValueError,TypeError,KeyError,AttributeError):
        return fail("invalid_request",400)
    if not mail_allowed(email):
        return fail("try_again_later",429)
    u=get_user_model().objects.filter(username=email,is_staff=False,is_active=True).first()
    if u:
        mail_queue.issue(u,"reset",d.get("lang","en"))
    return reply({"status":"check_email"},202)

@require_POST
def reset_password(request):
    if panel(request):
        return fail("not_found",404)
    try:
        d=data(request)
        uid,token=d["token"].split(":",1)
        pk=int(urlsafe_base64_decode(uid).decode())
        with transaction.atomic():
            u=get_user_model().objects.filter(pk=pk,is_staff=False,is_active=True).first()
            if not u or not default_token_generator.check_token(u,token):
                return fail("invalid_token",400)
            validate_password(d["password"],u)
            old=u.password
            u.set_password(d["password"])
            # Compare-and-swap prevents reuse after a concurrent password change.
            if not get_user_model().objects.filter(pk=pk,password=old,is_active=True,is_staff=False).update(password=u.password):
                return fail("invalid_token",400)
        return reply({"ok":True})
    except (ValidationError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return fail("invalid_request",400)

@require_POST
@guard("teacher")
def meeting_link(request,pk):
    d=data(request)
    with schedule().write() as db:
        set_link(db,pk,d["url"])
    return reply({"ok":True})

# Each endpoint derives the student from the authenticated account, or from the
# teacher-only route. Client-supplied student IDs are never accepted on student routes.
from . import chat as chat_store

def chat_user(pk):
    u=get_user_model().objects.filter(pk=pk,is_staff=False,is_active=True).first()
    if not u:
        raise PermissionError("student unavailable")
    return u

def chat_action(request,who,role):
    s=schedule()
    if request.method=="GET":
        before=request.GET.get("before")
        return reply(chat_store.history(s,str(who.pk),role,int(before) if before else None))
    d=data(request)
    return reply({"id":chat_store.send(s,str(who.pk),role,d["token"],d["body"],d["topic"])},201)

@require_http_methods(["GET","POST"])
@guard("student")
def student_chat(request):
    return chat_action(request,request.user,"student")

@require_http_methods(["GET","POST"])
@guard("teacher")
def teacher_chat(request,pk):
    return chat_action(request,chat_user(pk),"teacher")

@require_POST
@guard("student")
def student_chat_read(request):
    chat_store.mark_read(schedule(),student(request),"student",data(request)["through"])
    return reply({"ok":True})

@require_POST
@guard("teacher")
def teacher_chat_read(request,pk):
    u=chat_user(pk)
    chat_store.mark_read(schedule(),str(u.pk),"teacher",data(request)["through"])
    return reply({"ok":True})

@require_POST
@guard("student")
def student_chat_close(request):
    return reply({"batch":chat_store.close(schedule(),student(request),targets=chat_targets(request.user))})

@require_POST
@guard("teacher")
def teacher_chat_close(request,pk):
    who=chat_user(pk)
    return reply({"batch":chat_store.close(schedule(),str(who.pk),targets=chat_targets(who))})

def agreement_action(request,who,role):
    s=schedule()
    if request.method=="GET":
        return reply(chat_store.agreement(s,str(who.pk)))
    d=data(request)
    if d.get("action")=="propose":
        return reply(chat_store.propose(s,str(who.pk),role,d["expected"],d["through"],d["summary"],d["next_step"]))
    if d.get("action")=="approve":
        return reply(chat_store.approve(s,str(who.pk),role,d["id"],targets=chat_targets(who)))
    if d.get("action")=="reject":
        return reply(chat_store.reject(s,str(who.pk),role,d["id"]))
    raise ValueError("invalid action")

@require_http_methods(["GET","POST"])
@guard("student")
def student_agreement(request):
    return agreement_action(request,request.user,"student")

@require_http_methods(["GET","POST"])
@guard("teacher")
def teacher_agreement(request,pk):
    return agreement_action(request,chat_user(pk),"teacher")

@require_GET
@guard("teacher")
def chat_students(request):
    users=get_user_model().objects.filter(is_staff=False,is_active=True).order_by("pk")[:500]
    s=schedule()
    return reply({"students":[{"id":u.pk,"name":u.first_name or u.username,
           "unread":chat_store.history(s,str(u.pk),"teacher")["unread"]} for u in users]})

@require_GET
def chat_page(request):
    from django.http import HttpResponse
    from pathlib import Path
    if not panel(request):
        from .student_views import page,student_session
        if not student_session(request):
            return page(request,"chat")
    if panel(request) and not (request.user.is_authenticated and request.user.is_active and request.user.is_staff):
        from django.shortcuts import redirect
        return redirect('/')
    name="teacher-chat.html" if panel(request) else "student-chat.html"
    if name=="student-chat.html":
        from django.shortcuts import render
        response=render(request,name,{"signed_in":True})
    else:
        from django.shortcuts import render
        response=render(request,name)
    response["X-Robots-Tag"]="noindex, nofollow"
    response["Cache-Control"]="no-store"
    return response

@require_POST
@guard("student")
def create_order(request):
    from . import crypto
    s=schedule()
    paypal=paypal_sandbox.configured()
    networks=crypto.enabled(s)
    if not paypal and not networks:
        return fail("checkout_disabled",503)
    d=data(request)
    def payable(amount,currency):
        return (paypal and paypal_sandbox.supports_amount(amount,currency)) or (bool(networks) and currency=="USD" and amount>0 and amount==amount.quantize(Decimal(".01")))
    return reply(orders.create_package(s,student(request),d["token"],d["package"],d["lessons"],d["zone"],d["language"],payable=payable),201)

@require_GET
@guard("student")
def order_detail(request,pk):
    return reply(orders.get(schedule(),student(request),pk))

@require_POST
@guard("student")
def order_cancel(request,pk):
    return reply(orders.cancel(schedule(),student(request),pk))

# All PayPal calls are sandbox-only and disabled by default.
from . import paypal_sandbox
from django.views.decorators.csrf import csrf_exempt
from urllib.error import URLError

@require_POST
@guard("student")
def paypal_create(request,pk):
    if not paypal_sandbox.enabled():
        return fail("checkout_disabled",503)
    try:
        return reply(paypal_sandbox.create(schedule(),student(request),pk,settings.PUBLIC_HOST))
    except URLError:
        return fail("provider_unavailable",503)

@require_POST
@guard("student")
def paypal_capture(request,pk):
    if not paypal_sandbox.enabled():
        return fail("checkout_disabled",503)
    try:
        return reply(paypal_sandbox.capture(schedule(),student(request),pk))
    except URLError:
        return fail("provider_unavailable",503)

@csrf_exempt
@require_POST
def paypal_webhook(request):
    if panel(request) or not paypal_sandbox.enabled():
        return fail("checkout_disabled",404)
    try:
        paypal_sandbox.webhook(schedule(),data(request,limit=262144),request.headers)
        return reply({"ok":True})
    except PermissionError:
        return fail("invalid_webhook",403)
    except URLError:
        return fail("provider_unavailable",503)
    except (ValueError,TypeError,KeyError,OverflowError):
        return fail("invalid_webhook",400)

@require_GET
def checkout_options(request):
    if panel(request):
        return fail("not_found",404)
    from . import crypto
    networks=crypto.enabled(schedule())
    from . import bsc_pool
    return reply({"holds":paypal_sandbox.configured() or bool(networks), "paypal_sandbox":paypal_sandbox.configured(), "live":False, "ton":False, "crypto":networks,"bsc_status":bsc_pool.availability_status(schedule())})

def chat_targets(who):
    from .chat_mailer import configured_teacher
    return {"student":mail_queue.target(who),"teacher":mail_queue.target(configured_teacher())}

def mail_preference_action(request):
    u=request.user
    if request.method=="GET":
        return reply(mail_queue.preference(u))
    d=data(request)
    action=d.get("action")
    if action=="settings":
        return reply(mail_queue.set_preference(u,d["lang"],d["enabled"]))
    if action in ("request","verify") and mail_queue.verified(u):
        return reply(mail_queue.preference(u))
    if action=="request":
        if not mail_transport.ready():
            return fail("email_unavailable",503)
        if not u.email or not mail_allowed(u.email.lower()):
            return fail("try_again_later",429)
        mail_queue.issue(u,"confirm",d.get("lang","en"))
        return reply({"status":"check_email"},202)
    if action=="verify":
        return reply(mail_queue.preference(u)) if mail_queue.verify(u,d["token"],"confirm") else fail("invalid_token",400)
    return fail("invalid_request",400)

@require_http_methods(["GET","POST"])
@guard("student")
def student_mail_preferences(request):
    return mail_preference_action(request)

@require_http_methods(["GET","POST"])
@guard("teacher")
def teacher_mail_preferences(request):
    return mail_preference_action(request)

@require_GET
@guard("teacher")
def teacher_mail_status(request):
    from .chat_mailer import status
    return reply({**mail_queue.status(),"chat":status(schedule())})

@require_POST
@guard("teacher")
def teacher_cancel(request,pk):
    schedule().cancel(student(request),pk,teacher=True)
    return reply({"ok":True})

@require_http_methods(["GET","POST"])
@guard("teacher")
def admin_mail_preferences(request):
    if not request.user.is_superuser:
        return fail("forbidden",403)
    from . import admin_mail
    if request.method=="POST":
        admin_mail.configure(request.user,data(request))
    return reply(admin_mail.status(schedule(),request.user))
