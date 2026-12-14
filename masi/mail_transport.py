"""Django SMTP backend with explicit pre-DATA and post-DATA outcome handling."""
import smtplib
import ssl
from django.conf import settings
from django.core.mail import EmailMessage, get_connection

def ready():
    return bool(settings.SMTP_CONFIGURED)

def response(code):
    return ("retry", "smtp_temporary") if 400 <= code < 500 else ("failed", "smtp_rejected") if 500 <= code < 600 else ("uncertain", "smtp_unknown_response")

def send(subject, body, recipient):
    if not ready():
        return "retry", "configuration_unavailable"
    conn = None
    try:
        conn = get_connection(fail_silently=False)
        # TLS uses Django's default certificate/hostname-verifying SSL context.
        conn.open()
    except ssl.SSLCertVerificationError:
        return "failed", "tls_certificate"
    except smtplib.SMTPResponseException as exc:
        return response(exc.smtp_code)
    except smtplib.SMTPNotSupportedError:
        return "failed", "smtp_protocol"
    except (OSError, smtplib.SMTPException):
        return "retry", "connection_unavailable"
    except Exception:
        return "failed", "transport_configuration"
    try:
        # Exactly one recipient; an explicit negative SMTP response is definitive.
        message = EmailMessage(subject, body, settings.DEFAULT_FROM_EMAIL, [recipient], connection=conn)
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
        try:
            conn.close()
        except Exception:
            pass
