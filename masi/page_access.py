"""Server-rendered accessibility labels used before browser scripts load."""
COPY = {
    "en": ("Skip to main content", "Student account", "If the account form does not appear, reload the page or contact support.", "Contact support"),
    "fa": ("رفتن به محتوای اصلی", "حساب زبان‌آموز", "اگر فرم حساب باز نشد، صفحه را دوباره بارگذاری کنید یا با پشتیبانی تماس بگیرید.", "تماس با پشتیبانی"),
    "zh": ("跳到主要内容", "学员账户", "如果表单未显示，请重新加载页面或联系支持。", "联系支持"),
    "tr": ("Ana içeriğe geç", "Öğrenci hesabı", "Hesap formu açılmazsa sayfayı yenileyin veya destekle iletişime geçin.", "Destekle iletişime geç"),
    "ru": ("Перейти к основному содержимому", "Кабинет ученика", "Если форма не открылась, обновите страницу или обратитесь в поддержку.", "Связаться с поддержкой"),
    "uk": ("Перейти до основного вмісту", "Кабінет учня", "Якщо форма не відкрилася, оновіть сторінку або зверніться до підтримки.", "Зв’язатися з підтримкою"),
    "ar": ("انتقل إلى المحتوى الرئيسي", "حساب الطالب", "إذا لم يظهر نموذج الحساب، أعد تحميل الصفحة أو تواصل مع الدعم.", "تواصل مع الدعم"),
}

def labels(lang):
    return dict(zip(("skip", "account", "fallback", "support"), COPY.get(lang, COPY["en"])))
