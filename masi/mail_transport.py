"""Django SMTP backend with explicit pre-DATA and post-DATA outcome handling."""
import smtplib
import ssl
import os
from email.mime.image import MIMEImage
from email.utils import formataddr, parseaddr
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, EmailMultiAlternatives, get_connection
from . import smtp_profile

PROFILE_ERRORS = (OSError, ValueError, ValidationError)

def summary():
    try:
        profile = smtp_profile.read()
    except PROFILE_ERRORS:
        return dict(source="invalid", configured=False, email="", notifications=False)
    if profile:
        return dict(source="panel", configured=True, email=profile["email"], notifications=profile["notifications"])
    return dict(source="server", configured=bool(settings.SMTP_CONFIGURED),
                email=parseaddr(settings.DEFAULT_FROM_EMAIL)[1] if settings.SMTP_CONFIGURED else "",
                notifications=os.environ.get("MASI_NOTIFICATIONS_ENABLED")=="1")

def ready():
    return summary()["configured"]

def notifications_ready():
    info = summary()
    return info["configured"] and info["notifications"]

def profile_connection(profile):
    return get_connection(backend="django.core.mail.backends.smtp.EmailBackend",
                          host=smtp_profile.HOST, port=smtp_profile.PORT,
                          username=profile["email"], password=profile["password"],
                          use_tls=True, use_ssl=False, timeout=settings.EMAIL_TIMEOUT,
                          fail_silently=False)

def probe(profile):
    """Authenticate over verified STARTTLS; never send a test email."""
    conn = None
    try:
        conn = profile_connection(profile)
        if not conn.open():
            return "connection_unavailable"
        return ""
    except smtplib.SMTPAuthenticationError:
        return "smtp_authentication"
    except ssl.SSLCertVerificationError:
        return "tls_certificate"
    except (OSError, smtplib.SMTPException):
        return "connection_unavailable"
    finally:
        _close(conn)

def _close(conn):
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def response(code):
    return ("retry", "smtp_temporary") if 400 <= code < 500 else ("failed", "smtp_rejected") if 500 <= code < 600 else ("uncertain", "smtp_unknown_response")

def send(subject, body, recipient, html_body=None):
    conn = None
    try:
        profile = smtp_profile.read()
    except PROFILE_ERRORS:
        return "retry", "configuration_unavailable"
    if profile is None and not settings.SMTP_CONFIGURED:
        return "retry", "configuration_unavailable"
    try:
        conn = profile_connection(profile) if profile else get_connection(fail_silently=False)
        sender = formataddr(("Masi English Support", profile["email"])) if profile else settings.DEFAULT_FROM_EMAIL
        # TLS uses Django's default certificate/hostname-verifying SSL context.
        conn.open()
    except ssl.SSLCertVerificationError:
        _close(conn)
        return "failed", "tls_certificate"
    except smtplib.SMTPResponseException as exc:
        _close(conn)
        return response(exc.smtp_code)
    except smtplib.SMTPNotSupportedError:
        _close(conn)
        return "failed", "smtp_protocol"
    except (OSError, smtplib.SMTPException):
        _close(conn)
        return "retry", "connection_unavailable"
    except Exception:
        _close(conn)
        return "failed", "transport_configuration"
    try:
        # Exactly one recipient; an explicit negative SMTP response is definitive.
        if html_body is None:
            message = EmailMessage(subject, body, sender, [recipient], connection=conn)
        else:
            message = EmailMultiAlternatives(subject, body, sender, [recipient], connection=conn)
            message.attach_alternative(html_body, "text/html")
            from .rose_letter import ART_CID, inline_art
            if 'src="cid:' + ART_CID + '"' in html_body and (art := inline_art()):
                part = MIMEImage(art, _subtype="jpeg")
                part.add_header("Content-ID", f"<{ART_CID}>")
                part.add_header("Content-Disposition", "inline", filename="masi-rose.jpg")
                message.attach(part)
        return ("accepted", "") if conn.send_messages([message]) == 1 else ("uncertain", "acceptance_unknown")
    except smtplib.SMTPRecipientsRefused as exc:
        codes = [v[0] for v in exc.recipients.values()]
        return response(codes[0]) if len(codes) == 1 else ("uncertain", "acceptance_unknown")
    except (smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as exc:
        return response(exc.smtp_code)
    except Exception:
        # A disconnect or timeout after DATA might follow acceptance. Never retry.
        return "uncertain", "acceptance_unknown"
    finally:
        _close(conn)
