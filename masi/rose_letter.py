"""Localized registration-only mail with no external assets, links or tracking."""
import re
from pathlib import Path
from django.template.loader import render_to_string


COPY = {
    "en": (
        "Your Masi English verification code", "Email verification", "Verify your email",
        "Use this code on Masi English to verify your email address and finish creating your account.",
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

ACCOUNT = {"en": "Account", "fa": "حساب کاربری", "zh": "账户", "tr": "Hesap",
           "ru": "Аккаунт", "uk": "Акаунт", "ar": "الحساب"}


ART_CID = "masi-rose-studio-banner"
ART_PATH = Path(__file__).parent / "templates" / "mail" / "rose-studio-verify.jpg"

def inline_art():
    """Only approved first-party artwork; never fetch URLs while composing mail."""
    try:
        with ART_PATH.open("rb") as image:
            data = image.read(20_001)
    except OSError:
        return None
    return data if 0 < len(data) <= 20_000 and data.startswith(b"\xff\xd8") else None


def prepare(lang, code, recipient):
    if not re.fullmatch(r"[0-9]{8}", code):
        raise ValueError("An eight-digit verification code is required")
    if lang not in COPY:
        lang = "en"
    subject, eyebrow, title, lead, expires, ignore, private, security = COPY[lang]
    rtl = lang in {"fa", "ar"}
    html_body = render_to_string("mail/studio-minimal.html", {
        "lang": lang, "direction": "rtl" if rtl else "ltr", "align": "right" if rtl else "left",
        "eyebrow": eyebrow, "title": title, "lead": lead, "code": code, "expires": expires,
        "ignore": ignore, "private": private, "security": security, "account": ACCOUNT[lang],
        "art_cid": ART_CID if inline_art() else None,
    })
    # Keep the actual code a separate, contiguous line for reading and copying.
    plain_body = f"{title}\n\n{lead}\n\n{expires}\n{ignore}\n{private}\n\nMasi English · {security}\n\n{code}"
    return subject, plain_body, recipient, html_body
