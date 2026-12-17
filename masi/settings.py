import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

DEBUG = os.environ.get("MASI_DEV") == "1"
SECRET_KEY = os.environ.get("MASI_SECRET_KEY", "")
if DEBUG and not SECRET_KEY:
    SECRET_KEY = "local-development-only-not-for-deployment"
if not DEBUG and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("MASI_SECRET_KEY must contain at least 50 characters")
PUBLIC_HOST = os.environ.get("MASI_PUBLIC_HOST", "masienglish.ir")
PANEL_HOST = os.environ.get("MASI_PANEL_HOST", "panel.masienglish.ir")
if PUBLIC_HOST == PANEL_HOST:
    raise ImproperlyConfigured("public and teacher hosts must differ")
ALLOWED_HOSTS = [PUBLIC_HOST, PANEL_HOST] + (["localhost","127.0.0.1","testserver"] if DEBUG else [])
DATA_DIR = Path(os.environ.get("MASI_DATA_DIR", "/var/lib/masi-english"))
DATABASES = {"default":{"ENGINE":"django.db.backends.sqlite3","NAME":DATA_DIR/"auth.sqlite3","OPTIONS":{"timeout":20}}}
SCHEDULE_DB = DATA_DIR/"schedule.sqlite3"
ROOT_URLCONF = "masi.urls"
WSGI_APPLICATION = "masi.wsgi.application"
INSTALLED_APPS = ["django.contrib.auth","django.contrib.contenttypes","django.contrib.sessions","django.contrib.messages","django.contrib.admin","django.contrib.staticfiles","masi.student_identity"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware","django.contrib.sessions.middleware.SessionMiddleware","django.middleware.common.CommonMiddleware","django.middleware.csrf.CsrfViewMiddleware","django.contrib.auth.middleware.AuthenticationMiddleware","django.contrib.messages.middleware.MessageMiddleware","django.middleware.clickjacking.XFrameOptionsMiddleware"]
TEMPLATES = [{"BACKEND":"django.template.backends.django.DjangoTemplates","DIRS":[Path(__file__).parent/"templates"],"APP_DIRS":True,"OPTIONS":{"context_processors":["django.template.context_processors.request","masi.branding.context","masi.ribbon_header.context","django.contrib.auth.context_processors.auth","django.contrib.messages.context_processors.messages"]}}]
AUTH_PASSWORD_VALIDATORS = [{"NAME":"django.contrib.auth.password_validation."+n} for n in ("UserAttributeSimilarityValidator","MinimumLengthValidator","CommonPasswordValidator","NumericPasswordValidator")]
SESSION_COOKIE_DOMAIN = None
CSRF_COOKIE_DOMAIN = None
CSRF_FAILURE_VIEW = 'masi.teacher_login.csrf_failure'
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SECURE_SSL_REDIRECT = not DEBUG
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO","https")
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en"
STATIC_URL = "/static/"
STATIC_ROOT = DATA_DIR/"static"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
# Authenticated outbound submission only; incomplete settings fail closed.
from email.utils import parseaddr, formataddr
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
SMTP_REQUESTED = os.environ.get("MASI_SMTP_ENABLED") == "1"
EMAIL_HOST = os.environ.get("MASI_SMTP_HOST", "").strip()
EMAIL_HOST_USER = os.environ.get("MASI_SMTP_USER", "").strip()
EMAIL_HOST_PASSWORD = os.environ.get("MASI_SMTP_PASSWORD", "")
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_USE_SSL = False
EMAIL_TIMEOUT = 10
PASSWORD_RESET_TIMEOUT = 3600
sender = os.environ.get("MASI_FROM_EMAIL", "support@"+PUBLIC_HOST)
sender_address = parseaddr(sender)[1]
SMTP_CONFIG_ERROR = ""
try:
    validate_email(sender_address)
    if any(c in sender for c in ("\r", "\n")):
        raise ValidationError("invalid sender")
    if os.environ.get("MASI_SMTP_PORT", "587") != "587" or os.environ.get("MASI_SMTP_TLS", "starttls") != "starttls":
        raise ValidationError("invalid submission protocol")
    if not all((EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD)) or any(c.isspace() for c in EMAIL_HOST) or "/" in EMAIL_HOST:
        raise ValidationError("missing submission settings")
except (ValidationError, ValueError):
    SMTP_CONFIG_ERROR = "incomplete_or_invalid_submission_settings"
SMTP_CONFIGURED = SMTP_REQUESTED and not SMTP_CONFIG_ERROR
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend" if SMTP_CONFIGURED else "django.core.mail.backends.dummy.EmailBackend"
DEFAULT_FROM_EMAIL = formataddr(("Masi English Support", sender_address))

# Keep the external identity route and browser script entirely dormant until
# owner activation and completion of the Google OAuth brand/privacy checklist.
GOOGLE_STUDENT_ENABLED = os.environ.get("MASI_GOOGLE_STUDENT_ENABLED") == "1"
GOOGLE_STUDENT_BRAND_READY = os.environ.get("MASI_GOOGLE_STUDENT_BRAND_READY") == "1"
GOOGLE_STUDENT_CLIENT_ID = os.environ.get("MASI_GOOGLE_STUDENT_CLIENT_ID", "").strip()
