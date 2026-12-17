"""Private, explicitly submitted website support. No implicit chat forwarding."""
import hashlib
import secrets
import time

from django.conf import settings
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.middleware.csrf import get_token
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_GET
from . import web, support_image, support_mail

DDL = """
CREATE TABLE IF NOT EXISTS support_tickets (
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, subject TEXT NOT NULL, created INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open',
 name TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
 locale TEXT NOT NULL DEFAULT '', page_path TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS support_owner ON support_tickets(owner, created);
CREATE TABLE IF NOT EXISTS support_messages (
 id INTEGER PRIMARY KEY, ticket_id TEXT NOT NULL, role TEXT NOT NULL,
 text TEXT NOT NULL, created INTEGER NOT NULL, update_id INTEGER, bot TEXT, UNIQUE(bot,update_id)
);
CREATE TABLE IF NOT EXISTS support_delivery (
 message_id INTEGER PRIMARY KEY, chat INTEGER NOT NULL, telegram_message INTEGER NOT NULL,
 bot TEXT NOT NULL, UNIQUE(bot, chat, telegram_message)
);
CREATE TABLE IF NOT EXISTS support_requests (
 owner TEXT NOT NULL, request_id TEXT NOT NULL, ticket_id TEXT NOT NULL, PRIMARY KEY(owner,request_id)
);
CREATE TABLE IF NOT EXISTS support_seen (
 ticket_id TEXT PRIMARY KEY, message_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS support_attachments (
 id TEXT PRIMARY KEY, message_id INTEGER NOT NULL UNIQUE REFERENCES support_messages(id),
 mime TEXT NOT NULL, content BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS support_cursor (
 bot TEXT PRIMARY KEY, offset INTEGER NOT NULL
);
"""


def prepare():
    schedule = web.schedule()
    with schedule.connect() as db:
        db.executescript(DDL+support_mail.DDL)
    return schedule


def identity(request):
    if request.user.is_authenticated:
        return 'u:' + str(request.user.pk)
    token = request.session.get('support_owner')
    if not token:
        token = secrets.token_urlsafe(32)
        request.session['support_owner'] = token
    return 'g:' + hashlib.sha256(token.encode()).hexdigest()


def clean(text, maximum):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= maximum:
        raise ValueError('invalid_support_input')
    if any((ord(c)<32 and c not in '\n\t') or 0xd800<=ord(c)<=0xdfff for c in text):
        raise ValueError('invalid_support_input')
    return text.strip()


def messages_for(db, ticket_id, limit):
    rows=db.execute("""SELECT m.id,m.role,m.text,m.created,a.id AS attachment_id,
                       a.mime,length(a.content) AS attachment_size
                       FROM support_messages m LEFT JOIN support_attachments a ON a.message_id=m.id
                       WHERE m.ticket_id=? ORDER BY m.id DESC LIMIT ?""",(ticket_id,limit)).fetchall()
    return [dict(id=m['id'],role=m['role'],text=m['text'],created=m['created'],
                 attachment={'url':'/api/support/attachment/'+m['attachment_id'],
                             'type':m['mime'],'size':m['attachment_size']} if m['attachment_id'] else None)
            for m in reversed(rows)]


@require_GET
def download(request,attachment):
    staff=web.panel(request)
    if staff and not (request.user.is_authenticated and request.user.is_active
                      and request.user.is_staff and request.user.is_superuser):
        return web.fail('not_found',404)
    if len(attachment)!=40 or any(c not in '0123456789abcdef' for c in attachment):
        return web.fail('not_found',404)
    with prepare().connect() as db:
        row=db.execute("""SELECT a.mime,a.content FROM support_attachments a
            JOIN support_messages m ON m.id=a.message_id JOIN support_tickets t ON t.id=m.ticket_id
            WHERE a.id=? AND (? OR t.owner=?)""",(attachment,staff,'' if staff else identity(request))).fetchone()
    if not row or row['mime'] not in support_image.EXTENSIONS:
        return web.fail('not_found',404)
    response=HttpResponse(row['content'],content_type=row['mime'])
    response['Content-Disposition']='attachment; filename="support-screenshot.'+support_image.EXTENSIONS[row['mime']]+'"'
    response['X-Content-Type-Options']='nosniff'
    response['Cache-Control']='private, no-store'
    response['X-Robots-Tag']='noindex, nofollow'
    return response


def listing(db, owner):
    out = []
    for row in db.execute('SELECT id,subject,created,status FROM support_tickets WHERE owner=? ORDER BY created DESC,id DESC LIMIT 20',(owner,)):
        ticket = dict(row)
        ticket['messages'] = messages_for(db,row['id'],60)
        seen=db.execute('SELECT message_id FROM support_seen WHERE ticket_id=?',(row['id'],)).fetchone()
        ticket['unread']=db.execute("SELECT COUNT(*) FROM support_messages WHERE ticket_id=? AND role='staff' AND id>?",
                                    (row['id'],seen[0] if seen else 0)).fetchone()[0]
        out.append(ticket)
    return out


@require_http_methods(['GET','POST'])
@csrf_protect
def endpoint(request):
    if web.panel(request):
        return web.fail('not_found',404)
    owner = identity(request)
    schedule = prepare()
    if request.method == 'GET':
        with schedule.connect() as db:
            tickets=listing(db,owner)
            return web.reply({'tickets':tickets,'csrf':get_token(request),'unread':sum(t['unread'] for t in tickets)})
    try:
        limit=16384+support_image.MAX_B64
        payload = web.data(request,limit=limit)
        if set(payload)=={'read_ticket_id'}:
            tid=payload['read_ticket_id']
            if not isinstance(tid,str):
                raise ValueError
            with schedule.write() as db:
                if not db.execute('SELECT 1 FROM support_tickets WHERE owner=? AND id=?',(owner,tid)).fetchone():
                    return web.fail('not_found',404)
                last=db.execute('SELECT COALESCE(MAX(id),0) FROM support_messages WHERE ticket_id=?',(tid,)).fetchone()[0]
                db.execute("INSERT INTO support_seen VALUES(?,?) ON CONFLICT(ticket_id) DO UPDATE SET message_id=max(message_id,excluded.message_id)",(tid,last))
                tickets=listing(db,owner)
                return web.reply({'tickets':tickets,'unread':sum(t['unread'] for t in tickets)})
        alert=payload.pop('email_alert',False)
        if type(alert) is not bool:
            raise ValueError
        destination=support_mail.consent(request.user) if alert and 'ticket_id' not in payload else None
        picture=payload.pop('attachment',None)
        request_id=payload.pop('request_id',None)
        if request_id is not None:
            from uuid import UUID
            if not isinstance(request_id,str) or str(UUID(request_id,version=4))!=request_id:
                raise ValueError
        if 'text' not in payload or set(payload)-{'subject','text','ticket_id','name','email','path','locale'}:
            raise ValueError
        text = clean(payload['text'],2000)
        if picture is not None:
            try:
                picture=support_image.normalize(picture)
            except ValueError:
                return web.fail('invalid_support_attachment',400)
        existing = payload.get('ticket_id')
        if 'ticket_id' in payload:
            if not isinstance(existing,str) or len(existing)!=24:
                raise ValueError
        else:
            subject = clean(payload['subject'],100)
            name = clean(payload.get('name') or (request.user.get_full_name() if request.user.is_authenticated else ''),100)
            email = clean(payload.get('email') or (request.user.email if request.user.is_authenticated else ''),254)
            validate_email(email)
            locale=payload.get('locale','')
            page=payload.get('path','')
            if locale not in ('','fa','en','zh','tr','ru','uk','ar') or not isinstance(page,str) or len(page)>180:
                raise ValueError
            # Deliberately discard query strings, fragments, and sensitive account paths.
            page=page if page in ('/','/book','/en/','/fa/','/zh/','/tr/','/ru/','/uk/','/ar/') else ''

        now = int(time.time())
        with schedule.write() as db:
            if request_id:
                prior=db.execute('SELECT ticket_id FROM support_requests WHERE owner=? AND request_id=?',(owner,request_id)).fetchone()
                if prior:
                    return web.reply({'tickets':listing(db,owner),'ticket_id':prior[0]},200)
            recent = db.execute("""SELECT count(*) FROM support_messages m JOIN support_tickets t ON t.id=m.ticket_id
                WHERE t.owner=? AND m.role='visitor' AND m.created>?""",(owner,now-300)).fetchone()[0]
            total = db.execute("SELECT COUNT(*) FROM support_messages WHERE role='visitor' AND created>?",(now-60,)).fetchone()[0]
            if recent>=5 or total>=40:
                return web.fail('support_rate_limited',429)
            if existing:
                ticket=db.execute('SELECT status FROM support_tickets WHERE owner=? AND id=?',(owner,existing)).fetchone()
                if not ticket:
                    return web.fail('not_found',404)
                if ticket['status']=='closed':
                    return web.fail('support_closed',409)
                tid=existing
            else:
                tid=secrets.token_hex(12)
                db.execute('INSERT INTO support_tickets(id,owner,subject,created,name,email,locale,page_path) VALUES(?,?,?,?,?,?,?,?)',(tid,owner,subject,now,name,email,locale,page))
                if destination:
                    db.execute('INSERT INTO support_mail_consent VALUES(?,?,?)',(tid,*destination))
            if picture is not None:
                count=db.execute("SELECT COUNT(*) FROM support_attachments a JOIN support_messages m ON m.id=a.message_id WHERE m.ticket_id=?",(tid,)).fetchone()[0]
                if count>=5:
                    return web.fail('support_attachment_limit',429)
            message=db.execute("INSERT INTO support_messages(ticket_id,role,text,created) VALUES(?,'visitor',?,?)",(tid,text,now))
            if picture is not None:
                db.execute("INSERT INTO support_attachments VALUES(?,?,?,?)",
                           (secrets.token_hex(20),message.lastrowid,*picture))
            if request_id:
                db.execute('INSERT INTO support_requests VALUES(?,?,?)',(owner,request_id,tid))
            tickets=listing(db,owner)
            return web.reply({'tickets':tickets,'ticket_id':tid,'unread':sum(t['unread'] for t in tickets)},201)
    except (ValueError,TypeError,KeyError,ValidationError):
        return web.fail('invalid_support_input',400)
