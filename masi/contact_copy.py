"""Shared localized labels for public contact information."""
COPY = {
  "fa": [
    "تماس با مدرس",
    "ایمیل",
    "تلگرام",
    "وی‌چت",
    "واتساپ",
    "راه ارتباطی دیگر",
    "کپی شناسه",
    "شناسه کپی شد",
    "شناسه را انتخاب و کپی کنید."
  ],
  "en": [
    "Contact your teacher",
    "Email",
    "Telegram",
    "WeChat",
    "WhatsApp",
    "Other contact",
    "Copy ID",
    "ID copied",
    "Select and copy the ID."
  ],
  "zh": [
    "联系老师",
    "电子邮件",
    "Telegram",
    "微信",
    "WhatsApp",
    "其他联系方式",
    "复制微信号",
    "已复制",
    "请选择并复制微信号。"
  ],
  "tr": [
    "Öğretmeninizle iletişim",
    "E-posta",
    "Telegram",
    "WeChat",
    "WhatsApp",
    "Diğer iletişim",
    "Kimliği kopyala",
    "Kimlik kopyalandı",
    "Kimliği seçip kopyalayın."
  ],
  "ru": [
    "Связаться с преподавателем",
    "Электронная почта",
    "Telegram",
    "WeChat",
    "WhatsApp",
    "Другой способ связи",
    "Копировать ID",
    "ID скопирован",
    "Выделите и скопируйте ID."
  ],
  "uk": [
    "Зв’язатися з викладачем",
    "Електронна пошта",
    "Telegram",
    "WeChat",
    "WhatsApp",
    "Інший спосіб зв’язку",
    "Копіювати ID",
    "ID скопійовано",
    "Виділіть і скопіюйте ID."
  ],
  "ar": [
    "تواصل مع المدرّس",
    "البريد الإلكتروني",
    "تيليجرام",
    "وي تشات",
    "واتساب",
    "وسيلة تواصل أخرى",
    "نسخ المعرّف",
    "تم نسخ المعرّف",
    "حدّد المعرّف وانسخه."
  ]
}
KEYS = ("title","email","telegram","wechat","whatsapp","contact","copy","copied","select_copy")
def labels(lang):
    return {**dict(zip(KEYS,COPY[lang])), **dict(zip(("send_email","open_telegram","copy_wechat"),ACTIONS[lang]))}
def display_contacts(lang,contacts):
    names=labels(lang)
    return [dict(item,label=names[item["kind"]]) for item in contacts]

ACTIONS = {
    "fa": ("ارسال ایمیل", "باز کردن تلگرام", "کپی شناسهٔ وی‌چت"),
    "en": ("Send an email", "Open Telegram", "Copy WeChat ID"),
    "zh": ("发送邮件", "打开 Telegram", "复制微信号"),
    "tr": ("E-posta gönder", "Telegram’ı aç", "WeChat kimliğini kopyala"),
    "ru": ("Отправить письмо", "Открыть Telegram", "Скопировать ID WeChat"),
    "uk": ("Надіслати листа", "Відкрити Telegram", "Скопіювати ID WeChat"),
    "ar": ("أرسل بريدًا إلكترونيًا", "افتح تيليجرام", "انسخ معرّف وي تشات"),
}
