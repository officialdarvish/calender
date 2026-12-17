"""Student-only GIS popup: no Google access tokens, custom JWT parsing or silent linking."""
import hashlib
import json
import re
import secrets
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, OperationalError, connection, transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from masi import mail_queue, web
from masi.extras import LANGS
from .models import GoogleIdentity, GoogleIntent

CLIENT = re.compile(r"[0-9]+-[A-Za-z0-9_-]+\.apps\.googleusercontent\.com")
NONCE = re.compile(r"[A-Za-z0-9_-]{43}")
ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
DESTINATIONS = {"book", "classes", "chat"}
INTENT_LIFETIME = timedelta(minutes=5)
SESSION_ACTIVE_CAPACITY = 3  # Separate initiated tabs; no allocation on page view.
INTENT_CAPACITY = 300  # Global ceiling per lifetime, including consumed attempts.


def available(request):
    """Double opt-in: a client ID alone does not display or activate the feature."""
    return (
        settings.GOOGLE_STUDENT_ENABLED and settings.GOOGLE_STUDENT_BRAND_READY
        and bool(CLIENT.fullmatch(settings.GOOGLE_STUDENT_CLIENT_ID))
        and request.get_host().lower() == settings.PUBLIC_HOST.lower()
        and (settings.DEBUG or request.is_secure())
    )


def guarded(request):
    if not available(request):
        raise Http404
    expected = ("https://" if request.is_secure() else "http://") + settings.PUBLIC_HOST
    return (not request.user.is_authenticated
            and constant_time_compare(request.headers.get("Origin", ""), expected)
            and request.content_type == "application/json")


def payload(request, fields):
    if len(request.body) > 16000:
        raise ValueError
    data = json.loads(request.body)
    if type(data) is not dict or set(data) != fields or not all(isinstance(v, str) for v in data.values()):
        raise ValueError
    return data


def session_digest(request):
    key = request.session.session_key
    return salted_hmac("masi.google.intent-session", key, algorithm="sha256").hexdigest() if key else ""


def nonce_digest(nonce):
    return hashlib.sha256(nonce.encode("ascii")).hexdigest()


@require_POST
@csrf_protect
def intent(request):
    if not guarded(request):
        return web.fail("google_unavailable", 403)
    try:
        data = payload(request, {"lang", "next"})
    except (ValueError, UnicodeError):
        return web.fail("invalid_request", 400)
    now = timezone.now()
    lang = data["lang"] if data["lang"] in LANGS else "en"
    destination = data["next"] if data["next"] in DESTINATIONS else "book"
    nonce = secrets.token_urlsafe(32)
    try:
        with transaction.atomic():
            GoogleIntent.objects.filter(expires__lte=now).delete()
            if GoogleIntent.objects.count() >= INTENT_CAPACITY:
                return web.fail("google_unavailable", 429)
            if not request.session.session_key:
                request.session.create()
            session = session_digest(request)
            if GoogleIntent.objects.filter(session_hash=session, created__gte=now-timedelta(seconds=5)).exists():
                return web.fail("google_unavailable", 429)
            if GoogleIntent.objects.filter(session_hash=session, consumed=False).count() >= SESSION_ACTIVE_CAPACITY:
                return web.fail("google_unavailable", 429)
            GoogleIntent.objects.create(nonce_hash=nonce_digest(nonce), session_hash=session,
                                        created=now, expires=now+INTENT_LIFETIME, lang=lang, destination=destination)
    except OperationalError:
        return web.fail("google_unavailable", 503)
    return web.reply({"nonce": nonce})


def verified_token(credential):
    # Explicit timeout, Google's canonical cert endpoint and verifier only.
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token

    class BoundedRequest(Request):
        def __call__(self, *args, **kwargs):
            kwargs["timeout"] = 5
            return super().__call__(*args, **kwargs)

    return id_token.verify_oauth2_token(credential, BoundedRequest(),
                                       audience=settings.GOOGLE_STUDENT_CLIENT_ID)


def authoritative_identity(claims, nonce):
    if (
        claims.get("iss") not in ISSUERS or claims.get("aud") != settings.GOOGLE_STUDENT_CLIENT_ID
        or claims.get("azp", settings.GOOGLE_STUDENT_CLIENT_ID) != settings.GOOGLE_STUDENT_CLIENT_ID
        or not isinstance(claims.get("nonce"), str) or not constant_time_compare(claims["nonce"], nonce)
        or claims.get("email_verified") is not True
    ):
        raise ValueError
    subject = claims.get("sub")
    email = claims.get("email")
    if not isinstance(subject, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,255}", subject):
        raise ValueError
    if not isinstance(email, str) or len(email) > 150 or email.strip() != email:
        raise ValueError
    email = email.lower()
    validate_email(email)
    domain = email.rpartition("@")[2]
    # Google only attests continued control of Gmail or an authoritative Workspace
    # address. Require an exact hd match; aliases can still use existing email signup.
    if domain != "gmail.com" and (
        not isinstance(claims.get("hd"), str) or claims["hd"].lower() != domain
    ):
        raise ValueError
    name = claims.get("name")
    name = (" ".join(name.split()) if isinstance(name, str) else "")[:150] or "Student"
    return subject, email, name


@require_POST
@csrf_protect
def complete(request):
    if not guarded(request):
        return web.fail("google_unavailable", 403)
    try:
        data = payload(request, {"nonce", "credential", "lang"})
        if not NONCE.fullmatch(data["nonce"]) or not 1 <= len(data["credential"]) <= 12000:
            raise ValueError
    except (ValueError, UnicodeError):
        return web.fail("invalid_request", 400)
    session = session_digest(request)
    if not session:
        return web.fail("google_unavailable", 403)
    intent_key = nonce_digest(data["nonce"])
    query = GoogleIntent.objects.filter(nonce_hash=intent_key, session_hash=session,
                                       consumed=False, expires__gt=timezone.now())
    try:
        # Write first in the transaction: SQLite single-writer conditional update
        # consumes exactly once, including verification/cert failures.
        with transaction.atomic():
            if query.update(consumed=True) != 1:
                return web.fail("google_unavailable", 403)
            flow = GoogleIntent.objects.values("lang", "destination").get(nonce_hash=intent_key)
    except OperationalError:
        return web.fail("google_unavailable", 503)
    try:
        claims = verified_token(data["credential"])
        subject, email, name = authoritative_identity(claims, data["nonce"])
    except Exception:  # Provider/library errors must not leak JWTs or credentials to clients/logs.
        return web.fail("google_unavailable", 403)
    users = get_user_model()
    try:
        mail_queue.initialize()
        with transaction.atomic():
            identity = GoogleIdentity.objects.select_related("user").filter(subject=subject).first()
            if identity:
                user = identity.user
                if (not user.is_active or user.is_staff or user.is_superuser
                    or identity.verified_email != email or user.email.lower() != email):
                    return web.fail("google_unavailable", 403)
            else:
                # Any existing account (including inactive students or teachers) is
                # intentionally not linked. Sign in with email as before.
                if users.objects.filter(Q(username__iexact=email) | Q(email__iexact=email)).exists():
                    return web.fail("google_unavailable", 403)
                user = users.objects.create_user(username=email, email=email, first_name=name,
                                                 is_active=True, is_staff=False)
                GoogleIdentity.objects.create(subject=subject, user=user, verified_email=email)
                with connection.cursor() as cur:
                    cur.execute("INSERT INTO masi_verified_address VALUES (%s,%s,%s)",
                                [user.pk, mail_queue.address(user), mail_queue.now()])
                mail_queue.account_event(user, verified=True)
    except (IntegrityError, OperationalError):
        return web.fail("google_unavailable", 403)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    lang = data["lang"] if data["lang"] in LANGS else flow["lang"]
    target = "/" + flow["destination"] + "?" + urlencode({"lang": lang})
    return web.reply({"next": target})
