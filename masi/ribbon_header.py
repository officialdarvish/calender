"""Single role-aware configuration for common Masi English website chrome."""
from django.conf import settings
from .ribbon_copy import labels as ribbon_labels

LANGUAGES = {
    "fa":"فارسی","en":"English","zh":"简体中文","tr":"Türkçe",
    "ru":"Русский","uk":"Українська","ar":"العربية",
}
TEXT = {
    "fa":("خانه","مقاله‌ها","گفت‌وگو"), "en":("Home","Articles","Chat"),
    "zh":("首页","文章","私信"), "tr":("Ana sayfa","Makaleler","Sohbet"),
    "ru":("Главная","Статьи","Чат"), "uk":("Головна","Статті","Чат"),
    "ar":("الرئيسية","المقالات","المحادثة"),
}
PANEL_NAV = (
    ("dashboard","/","داشبورد","Dashboard",False),
    ("messages","/chat","پیام‌ها","Messages",False),
    ("packages","/packages/manage","پکیج‌ها و تریال","Packages and trial",False),
    ("content","/articles/manage","مدیریت محتوا","Content",False),
    ("email","/settings/email/","ایمیل","Email",True),
    ("payments","/payments/crypto","پرداخت‌ها · کریپتو","Payments · Crypto",True),
    ("backups","/backups/","بکاپ و بازیابی","Backups",True),
)


def public_labels(lang):
    return {**ribbon_labels(lang), **dict(zip(("home","articles","chat"), TEXT[lang]))}


def context(request):
    path=request.path
    raw=request.GET.get("lang")
    panel=request.get_host().split(":")[0].lower()==settings.PANEL_HOST.lower()
    user=getattr(request, "user", None)
    active=bool(user and user.is_authenticated and user.is_active)
    staff=active and user.is_staff
    signed=staff if panel else active and not staff
    auth=not panel and path.rstrip("/") == "/login"
    if panel:
        lang=raw if raw in ("fa","en") else "fa"
        panel_text={"fa":{"tagline":"پنل مدرس","language":"زبان پنل","menu":"منو","navigation":"منوی پنل","short":"FA","account":"خروج"},
                    "en":{"tagline":"Teacher panel","language":"Panel language","menu":"Menu","navigation":"Panel navigation","short":"EN","account":"Sign out"}}
        copy=panel_text[lang]
        rows=[
            dict(key=key,href=href,label=fa,en=en,dom_id={"dashboard":"panelHome","backups":"backupsLink"}.get(key))
            for key,href,fa,en,owner in PANEL_NAV if staff and (not owner or user.is_superuser)
        ]
        return {"ribbon_header":dict(panel=True,auth=False,signed=staff,lang=lang,copy=copy,rows=rows,
            languages=(("fa","فارسی"),("en","English")),home="/",localized=panel_text,language_mode="panel")}
    first=path.strip("/").split("/",1)[0]
    lang=first if first in LANGUAGES else raw if raw in LANGUAGES else "en"
    copy=public_labels(lang)
    home=f"/{lang}/"
    rows=[dict(key=key,dom_id=dom_id,href=href,label=copy[key]) for key,dom_id,href in (
        ("home","homeNav",home),("lessons","bookNav",f"/book?lang={lang}"),
        ("meet","meetNav",f"{home}#teacher-intro-title"),
        ("articles","articlesNav",f"{home}articles/"),("chat","chatNav",f"/chat?lang={lang}"),
    ) if not auth or key=="home"]
    if path == home:
        rows[2]["href"]="#teacher-intro-title"
    next_page=path.strip("/") if path.strip("/") in ("chat","classes") else "book"
    account_href=f"/classes?lang={lang}" if signed else f"/login?lang={lang}&next={next_page}&mode=signin"
    language_mode="redirect" if path=="/" or first in LANGUAGES or path.startswith("/articles/preview") else "local"
    return {"ribbon_header":dict(panel=False,auth=auth,signed=signed,lang=lang,copy=copy,rows=rows,
        next_page=next_page,languages=LANGUAGES.items(),home=home,account_href=account_href,
        localized={code:public_labels(code) for code in LANGUAGES},language_mode=language_mode)}
