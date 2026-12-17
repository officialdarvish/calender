"""Localized homepage-only Rose Ribbon navigation."""
KEYS = ("tagline", "lessons", "meet", "account", "language", "menu", "navigation", "short")
COPY = {
    "en": ("One-to-one English lessons", "Lessons", "Meet Masi", "My account", "Language", "Menu", "Main navigation", "EN"),
    "fa": ("کلاس‌های خصوصی زبان انگلیسی", "کلاس‌ها", "آشنایی با مسی", "حساب من", "زبان", "منو", "منوی اصلی", "FA"),
    "zh": ("一对一英语课程", "课程", "认识 Masi", "我的账户", "语言", "菜单", "主导航", "中文"),
    "tr": ("Bire bir İngilizce dersleri", "Dersler", "Masi ile tanış", "Hesabım", "Dil", "Menü", "Ana menü", "TR"),
    "ru": ("Индивидуальные уроки английского", "Уроки", "Знакомство с Masi", "Мой аккаунт", "Язык", "Меню", "Основное меню", "RU"),
    "uk": ("Індивідуальні уроки англійської", "Уроки", "Знайомство з Masi", "Мій акаунт", "Мова", "Меню", "Головне меню", "UK"),
    "ar": ("دروس إنجليزية فردية", "الدروس", "تعرّف على ماسي", "حسابي", "اللغة", "القائمة", "القائمة الرئيسية", "AR"),
}


def labels(lang):
    return dict(zip(KEYS, COPY[lang]))
