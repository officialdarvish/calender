"""Single role-aware configuration for common Masi English website chrome."""
from contextlib import closing
from pathlib import Path
import sqlite3

from django.conf import settings
from .ribbon_copy import labels as ribbon_labels
from .public_info import labels as info_labels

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
    ("support","/teacher/support/","مرکز پشتیبانی","Support center",True),
    ("payments","/payments/crypto","پرداخت‌ها · کریپتو","Payments · Crypto",True),
    ("backups","/backups/","بکاپ و بازیابی","Backups",True),
)


def public_labels(lang):
    return {**ribbon_labels(lang), **dict(zip(("home","articles","chat"), TEXT[lang])),
            "support":info_labels(lang)["support"]}


def article_languages():
    """Only show a header route if that locale actually has a published article."""
    uri=Path(settings.SCHEDULE_DB).resolve().as_uri()+"?mode=ro"
    try:
        with closing(sqlite3.connect(uri,uri=True,timeout=0.15)) as db:
            return tuple(lang for (lang,) in db.execute("SELECT DISTINCT lang FROM articles WHERE published=1")
                         if lang in LANGUAGES)
    except sqlite3.OperationalError:
        # Empty databases and temporary contention must never break public navigation.
        return ()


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
            dict(key=key,href=href,label=en if lang=="en" else fa,fa=fa,en=en,dom_id={"dashboard":"panelHome","backups":"backupsLink"}.get(key))
            for key,href,fa,en,owner in PANEL_NAV if staff and (not owner or user.is_superuser)
        ]
        return {"ribbon_header":dict(panel=True,auth=False,signed=staff,lang=lang,copy=copy,rows=rows,
            languages=(("fa","فارسی"),("en","English")),home="/",localized=panel_text,language_mode="panel",
            lang_query="?lang="+lang if raw in ("fa","en") else "")}
    first=path.strip("/").split("/",1)[0]
    lang=first if first in LANGUAGES else raw if raw in LANGUAGES else "en"
    copy=public_labels(lang)
    home=f"/{lang}/"
    published=article_languages() if not auth else ()
    rows=[dict(key=key,dom_id=dom_id,href=href,label=copy[key],hidden=key=="articles" and lang not in published)
          for key,dom_id,href in (
        ("home","homeNav",home),("lessons","bookNav",f"/book?lang={lang}"),
        ("meet","meetNav",f"{home}meet-masi/"),
        ("articles","articlesNav",f"{home}articles/"),
        ("chat","chatNav",f"/chat?lang={lang}"),
        ("support","supportNav",f"{home}support/"),
    ) if (not auth or key=="home") and (key!="articles" or published)
       and (key!="chat" or signed) and (key!="support" or not signed)]
    # Account navigation opens the dashboard, except from the booking flow.
    next_page="book" if path.rstrip("/")=="/book" else "classes"
    account_href=f"/classes?lang={lang}" if signed else f"/login?lang={lang}&next={next_page}&mode=signin"
    language_mode="redirect" if path=="/" or first in LANGUAGES or path.startswith("/articles/preview") else "local"
    return {"ribbon_header":dict(panel=False,auth=auth,signed=signed,lang=lang,copy=copy,rows=rows,
        next_page=next_page,article_languages=" ".join(published),languages=LANGUAGES.items(),home=home,account_href=account_href,
        localized={code:public_labels(code) for code in LANGUAGES},language_mode=language_mode)}
