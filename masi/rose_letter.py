"""Localized registration-only Rose Letter. Contains no tracking or recipient data."""
import re
from django.conf import settings
from django.template.loader import render_to_string
from django.urls import reverse


COPY = {
    "en": (
        "Your Masi English verification code", "Email verification", "Confirm your email",
        "Enter this code on Masi English to confirm your email and finish setting up your account.",
        "This code expires in 15 minutes.", "If you didn’t request this, you can ignore this email.",
        "Keep this code private.", "Account security",
    ),
    "fa": (
        "کد تأیید ایمیل مسی انگلیش", "تأیید ایمیل", "ایمیلتان را تأیید کنید",
        "این کد را در مسی انگلیش وارد کنید تا ایمیلتان تأیید و ساخت حسابتان تکمیل شود.",
        "این کد تا 15 دقیقه اعتبار دارد.", "اگر این کد را درخواست نکرده‌اید، این ایمیل را نادیده بگیرید.",
        "این کد را با کسی به اشتراک نگذارید.", "امنیت حساب",
    ),
    "zh": (
        "您的 Masi English 邮箱验证码", "邮箱验证", "确认您的邮箱",
        "请在 Masi English 输入此验证码，以确认邮箱并完成账户设置。",
        "此验证码将在 15 分钟后失效。", "如果您没有申请此验证码，可以忽略这封邮件。",
        "请勿与他人分享此验证码。", "账户安全",
    ),
    "tr": (
        "Masi English doğrulama kodunuz", "E-posta doğrulaması", "E-postanızı doğrulayın",
        "E-posta adresinizi doğrulamak ve hesabınızı oluşturmayı tamamlamak için bu kodu Masi English’te girin.",
        "Bu kod 15 dakika sonra geçerliliğini yitirir.", "Bu kodu siz istemediyseniz bu e-postayı yok sayabilirsiniz.",
        "Bu kodu kimseyle paylaşmayın.", "Hesap güvenliği",
    ),
    "ru": (
        "Ваш код подтверждения Masi English", "Подтверждение почты", "Подтвердите адрес почты",
        "Введите этот код на сайте Masi English, чтобы подтвердить адрес почты и завершить создание аккаунта.",
        "Код действителен 15 минут.", "Если вы не запрашивали код, проигнорируйте это письмо.",
        "Не сообщайте код другим.", "Безопасность аккаунта",
    ),
    "uk": (
        "Ваш код підтвердження Masi English", "Підтвердження пошти", "Підтвердьте адресу пошти",
        "Введіть цей код на сайті Masi English, щоб підтвердити адресу пошти та завершити створення акаунта.",
        "Код діє 15 хвилин.", "Якщо ви не запитували код, проігноруйте цей лист.",
        "Нікому не повідомляйте цей код.", "Безпека акаунта",
    ),
    "ar": (
        "رمز التحقق الخاص بك من Masi English", "التحقق من البريد الإلكتروني", "أكّد بريدك الإلكتروني",
        "أدخل هذا الرمز على موقع Masi English لتأكيد بريدك الإلكتروني وإكمال إنشاء حسابك.",
        "تنتهي صلاحية هذا الرمز بعد 15 دقيقة.", "إذا لم تطلب هذا الرمز، يمكنك تجاهل هذه الرسالة.",
        "لا تشارك هذا الرمز مع أي شخص.", "أمان الحساب",
    ),
}

# A first-party HTTPS URL with a fixed, publicly cacheable path. Never add email,
# message IDs, codes, parameters, redirects, or a request-derived origin.
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?", re.I)


def prepare(lang, code, recipient):
    if not re.fullmatch(r"[0-9]{8}", code):
        raise ValueError("An eight-digit verification code is required")
    if lang not in COPY:
        lang = "en"
    subject, eyebrow, title, lead, expires, ignore, private, security = COPY[lang]
    host = settings.PUBLIC_HOST
    art_url = "https://" + host + reverse("rose-letter-art") if len(host) <= 253 and DOMAIN.fullmatch(host) else ""
    rtl = lang in {"fa", "ar"}
    html_body = render_to_string("mail/rose-letter.html", {
        "lang": lang, "direction": "rtl" if rtl else "ltr", "align": "right" if rtl else "left",
        "eyebrow": eyebrow, "title": title, "lead": lead, "code": code, "expires": expires,
        "ignore": ignore, "private": private, "security": security, "art_url": art_url,
    })
    # Keep the actual code a separate, contiguous line for reading and copying.
    plain_body = f"{title}\n\n{lead}\n\n{expires}\n{ignore}\n{private}\n\nMasi English · {security}\n\n{code}"
    return subject, plain_body, recipient, html_body
