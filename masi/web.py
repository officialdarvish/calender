"""Server API foundation. UI and notification workers are separate milestones."""
import json, os, re, secrets
from datetime import datetime, date, time, timedelta, timezone
from functools import wraps
from zoneinfo import ZoneInfo
from django.conf import settings
from django.contrib.auth import authenticate, login, logout, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import IntegrityError
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from .lifecycle import LifecycleSchedule
from .scheduling import TEHRAN, Conflict, display
from .pricing import PriceChanged, saved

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
            except PriceChanged as exc:
                return reply({'error':'price_changed','price':exc.quote},409)
            except Conflict as exc:
                return fail(str(exc),409)
            except (ValueError,TypeError,KeyError,OverflowError):
                return fail("invalid_request",400)
        return run
    return decorate

def data(request):
    if request.content_type!="application/json" or len(request.body)>16384:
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
    if os.environ.get("MASI_SMTP_ENABLED")!="1":
        return fail("registration_temporarily_unavailable",503)
    try:
        d=data(request)
        email=d["email"].strip().lower()
        name=d["name"].strip()
        password=d["password"]
        validate_email(email)
        if len(email)>150 or not name or len(name)>150:
            raise ValueError()
        User=get_user_model()
        u=User(username=email,email=email,first_name=name,is_active=False,is_staff=False)
        validate_password(password,u)
        u.set_password(password)
        u.save(force_insert=True)
    except IntegrityError:
        return reply({"status":"check_email"},202)
    except (ValidationError,ValueError,TypeError,KeyError,AttributeError):
        return fail("invalid_registration",400)
    token=signing.dumps({"id":u.pk,"email":email},salt="masi.verify")
    # Only the configured public host is used in email; never trust request Host here.
    try:
        send_mail("Masi English: verification", "Verification code: "+token,
                  settings.DEFAULT_FROM_EMAIL,[email],fail_silently=False)
    except Exception:
        # Keep inactive; a resend workflow is required before production.
        return fail("email_unavailable",503)
    return reply({"status":"check_email"},202)

@require_POST
def verify(request):
    if panel(request):
        return fail("not_found",404)
    try:
        token=data(request)["token"]
        d=signing.loads(token,salt="masi.verify",max_age=86400)
        n=get_user_model().objects.filter(pk=d["id"],email=d["email"],is_staff=False,is_active=False).update(is_active=True)
    except (signing.BadSignature,ValueError,TypeError,KeyError):
        return fail("invalid_token",400)
    return reply({"ok":True}) if n else fail("invalid_token",400)

@require_GET
def slots(request):
    if panel(request):
        return fail("not_found",404)
    try:
        day=date.fromisoformat(request.GET["day"])
        zone=ZoneInfo(request.GET.get("zone","Asia/Tehran"))
        duration=int(request.GET.get("duration","25"))
        if duration not in (25,50):
            raise ValueError()
        local_begin=datetime.combine(day,time.min,zone)
        local_end=datetime.combine(day+timedelta(days=1),time.min,zone)
        a=local_begin.astimezone(TEHRAN).replace(minute=0,second=0,microsecond=0)-timedelta(hours=1)
        end=local_end.astimezone(TEHRAN)+timedelta(hours=1)
        s=schedule()
        out=[]
        while a<end:
            if display(int(a.timestamp()),zone.key).date()==day:
                status=s.state(a,duration)
                if status in ("free","reserved","short"):
                    out.append({"start":a.astimezone(timezone.utc).isoformat(),"local":a.astimezone(zone).isoformat(),"status":status})
            a+=timedelta(minutes=30)
        return reply({"slots":out,"zone":zone.key,"prices":s.prices()})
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
        return reply({"bookings":rows})
    d=data(request)
    pk=s.reserve(student(request),d["token"],start(d["start"]),d["duration"],move_id=d.get("move_id",0),price_revision=d.get("price_revision",0))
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
    schedule().set_window(begin,end,d["opened"])
    return reply({"ok":True})

@require_GET
@guard("teacher")
def teacher_bookings(request):
    s=schedule()
    with s.connect() as db:
        db.execute("BEGIN")
        rows=[dict(r) for r in db.execute("SELECT * FROM bookings ORDER BY start DESC LIMIT 500")]
        for row in rows:
            row["price"]=saved(db,row["id"])
    for r in rows:
        r["attendance"]=s.attendance_for(r["student"],r["id"])
    return reply({"bookings":rows})

@require_GET
def landing(request):
    from django.http import HttpResponse
    from pathlib import Path
    name="teacher.html" if panel(request) else "booking.html"
    html=(Path(__file__).parent/"templates"/name).read_text(encoding="utf-8")
    response=HttpResponse(html)
    response["X-Robots-Tag"]="noindex, nofollow"
    response["Cache-Control"]="no-store"
    return response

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
            rows.append({"time":dt.strftime("%H:%M"),"state25":s._state(db,t,25,clock),"state50":s._state(db,t,50,clock)})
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
    return reply({"prices":s.prices() if request.method=="GET" else s.set_prices(data(request))})
