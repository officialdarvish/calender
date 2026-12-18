"""Public content and draft lifecycle, persisted in local SQLite."""
import re
import sqlite3
from datetime import datetime,timezone
from urllib.parse import urlsplit
from .extras import LANGS

DDL="""
CREATE TABLE IF NOT EXISTS articles(
 id INTEGER PRIMARY KEY, lang TEXT NOT NULL, slug TEXT NOT NULL,
 group_key TEXT, title TEXT NOT NULL, description TEXT NOT NULL, body TEXT NOT NULL,
 image_url TEXT, alt TEXT NOT NULL, published INTEGER NOT NULL CHECK(published IN (0,1)),
 updated INTEGER NOT NULL, UNIQUE(lang,slug), UNIQUE(lang,group_key));
CREATE TABLE IF NOT EXISTS site_profiles(
 lang TEXT PRIMARY KEY, intro TEXT NOT NULL, telegram TEXT, whatsapp TEXT, contact TEXT);
CREATE TABLE IF NOT EXISTS teacher_public_contacts(
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), email TEXT NOT NULL, telegram TEXT NOT NULL, wechat TEXT NOT NULL);
"""
def initialize(s):
    with s.connect() as db:
        db.executescript(DDL)
def lang_ok(lang):
    if lang not in LANGS:
        raise ValueError('unsupported language')
    return lang
def text(value,maxlen,required=False):
    if not isinstance(value,str):
        raise ValueError('invalid text')
    value=value.strip()
    if len(value)>maxlen or (required and not value):
        raise ValueError('invalid text length')
    return value
def slug_ok(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*',value) or len(value)>100:
        raise ValueError('invalid slug')
    return value
def safe_url(url):
    if url is None or url=='':
        return None
    if not isinstance(url,str) or len(url)>2048 or any(ord(c)<33 or ord(c)==127 for c in url) or '\\' in url:
        raise ValueError('invalid URL')
    p=urlsplit(url)
    if p.scheme.lower()!='https' or not p.hostname or p.username or p.password:
        raise ValueError('HTTPS URL required')
    return url
def save_article(s,d):
    lang=lang_ok(d['lang'])
    slug=slug_ok(d['slug'])
    group=slug_ok(d['group_key']) if d.get('group_key') else None
    title=text(d['title'],200,True)
    description=text(d['description'],320,True)
    body=text(d['body'],50000,True)
    image=safe_url(d.get('image_url'))
    alt=text(d.get('alt',''),300, bool(image))
    if type(d['published']) is not bool:
        raise ValueError('invalid publication state')
    pk=d.get('id')
    if pk is not None and type(pk) is not int:
        raise ValueError('invalid article ID')
    clock=int(datetime.now(timezone.utc).timestamp())
    initialize(s)
    with s.write() as db:
        try:
            if pk is not None:
                old=db.execute('SELECT lang,slug FROM articles WHERE id=?',(pk,)).fetchone()
                if not old:
                    raise PermissionError('article unavailable')
                if (old['lang'],old['slug'])!=(lang,slug):
                    raise ValueError('article URL is immutable')
                db.execute("""UPDATE articles SET group_key=?,title=?,description=?,body=?,image_url=?,alt=?,published=?,updated=?
                    WHERE id=?""",(group,title,description,body,image,alt,int(d['published']),clock,pk))
                return pk
            return db.execute("""INSERT INTO articles(lang,slug,group_key,title,description,body,image_url,alt,published,updated)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",(lang,slug,group,title,description,body,image,alt,int(d['published']),clock)).lastrowid
        except sqlite3.IntegrityError:
            raise ValueError('duplicate article slug or translation group')
def list_articles(s,lang=None,published=True):
    initialize(s)
    with s.connect() as db:
        return [dict(r) for r in db.execute("""SELECT * FROM articles WHERE (? IS NULL OR lang=?)
           AND (?=0 OR published=1) ORDER BY updated DESC,id DESC""",(lang,lang,int(published)))]
def published_article_languages(s):
    initialize(s)
    with s.connect() as db:
        return [r['lang'] for r in db.execute('SELECT DISTINCT lang FROM articles WHERE published=1')]
def get_article(s,lang,slug):
    initialize(s)
    with s.connect() as db:
        r=db.execute('SELECT * FROM articles WHERE lang=? AND slug=? AND published=1',(lang,slug)).fetchone()
        return dict(r) if r else None
def get_by_id(s,pk):
    initialize(s)
    with s.connect() as db:
        r=db.execute('SELECT * FROM articles WHERE id=?',(pk,)).fetchone()
        return dict(r) if r else None
def translations(s,article):
    if not article['group_key']:
        return [article]
    initialize(s)
    with s.connect() as db:
        return [dict(r) for r in db.execute('SELECT lang,slug FROM articles WHERE group_key=? AND published=1 ORDER BY lang',(article['group_key'],))]
def profile(s,lang):
    initialize(s)
    with s.connect() as db:
        r=db.execute('SELECT * FROM site_profiles WHERE lang=?',(lang,)).fetchone()
        return dict(r) if r else {'lang':lang,'intro':'','telegram':None,'whatsapp':None,'contact':None}
def save_profile(s,d):
    lang=lang_ok(d['lang'])
    intro=text(d.get('intro',''),6000)
    telegram=safe_url(d.get('telegram'))
    whatsapp=safe_url(d.get('whatsapp'))
    contact=safe_url(d.get('contact'))
    initialize(s)
    with s.write() as db:
        db.execute("""INSERT INTO site_profiles VALUES(?,?,?,?,?) ON CONFLICT(lang) DO UPDATE SET
          intro=excluded.intro,telegram=excluded.telegram,whatsapp=excluded.whatsapp,contact=excluded.contact""",
          (lang,intro,telegram,whatsapp,contact))

def _saved_public_contacts(s):
    initialize(s)
    with s.connect() as db:
        row=db.execute("SELECT email,telegram,wechat FROM teacher_public_contacts WHERE singleton=1").fetchone()
    return dict(row) if row is not None else None

def _site_contact_defaults():
    from django.conf import settings
    if settings.PUBLIC_HOST.lower() == "masienglish.ir":
        # Public contact details supplied for this specific site; never used as SMTP settings.
        return {"email":"masibbz@gmail.com","telegram":"Msmb3","wechat":"wxid_auuqcr0y8ckj22"}
    return {"email":"","telegram":"","wechat":""}

def public_contact_settings(s):
    saved=_saved_public_contacts(s)
    return saved if saved is not None else _site_contact_defaults()

def save_public_contact_settings(s,d):
    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError
    email=text(d.get("email",""),254)
    telegram=text(d.get("telegram",""),64).removeprefix("@")
    wechat=text(d.get("wechat",""),64)
    if email:
        # Single ordinary mailbox, no URL parameters or header injection.
        if not re.fullmatch(r"[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+",email):
            raise ValueError("invalid public email")
        try:
            validate_email(email)
        except ValidationError:
            raise ValueError("invalid public email") from None
    if telegram and not re.fullmatch(r"[A-Za-z0-9_]{5,32}",telegram):
        raise ValueError("invalid Telegram username")
    if wechat and not re.fullmatch(r"[A-Za-z0-9_-]{6,64}",wechat):
        raise ValueError("invalid WeChat identifier")
    initialize(s)
    with s.write() as db:
        db.execute("""INSERT INTO teacher_public_contacts VALUES(1,?,?,?)
            ON CONFLICT(singleton) DO UPDATE SET email=excluded.email,telegram=excluded.telegram,wechat=excluded.wechat""",(email,telegram,wechat))

def public_contacts(s,lang,*,include_site_defaults=False):
    from urllib.parse import quote
    row=profile(s,lang)
    saved=_saved_public_contacts(s)
    common=saved if saved is not None else (_site_contact_defaults() if include_site_defaults else {"email":"","telegram":"","wechat":""})
    if saved is None and common["telegram"]:
        # Prefer an already configured localized Telegram link over the site seed.
        try:
            legacy=urlsplit(safe_url(row.get("telegram")) or "")
            if legacy.hostname in ("t.me","telegram.me") and legacy.path.strip("/"):
                common["telegram"]=""
        except (ValueError,TypeError):
            pass
    out=[]
    if common["email"]:
        out.append({"kind":"email","value":common["email"],"url":"mailto:"+quote(common["email"],safe="@.+-")})
    if common["telegram"]:
        out.append({"kind":"telegram","value":"@"+common["telegram"],"url":"https://t.me/"+common["telegram"]})
    if common["wechat"]:
        out.append({"kind":"wechat","value":common["wechat"],"url":None})
    for key,hosts in (("telegram",{"t.me","telegram.me"}),("whatsapp",{"wa.me","api.whatsapp.com","www.whatsapp.com","whatsapp.com"}),("contact",None)):
        if key=='telegram' and common['telegram']:
            continue
        try:
            url=safe_url(row.get(key))
            if not url:continue
            p=urlsplit(url)
            if hosts and (p.hostname not in hosts or not p.path.strip("/")):continue
            out.append({"kind":key,"url":url})
        except (ValueError,TypeError):
            continue
    return out
