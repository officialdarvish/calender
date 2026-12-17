"""Dedicated private Telegram bot polling. Run from the existing serialized timer."""
import hashlib
import json
import time
from urllib.request import build_opener, HTTPRedirectHandler, Request

from . import support, support_profile


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def api(token, method, data):
    try:
        req=Request('https://api.telegram.org/bot'+token+'/'+method,
                    json.dumps(data).encode(),{'Content-Type':'application/json'})
        with build_opener(NoRedirect()).open(req, timeout=5) as response:
            result=json.loads(response.read(2_000_000))
        if not result.get('ok'):
            raise ValueError
        return result['result']
    except (ValueError, KeyError, OSError):
        raise RuntimeError('support Telegram request failed') from None


def apply_updates(db, bot, chat, updates):
    for update in sorted(updates,key=lambda u:u['update_id']):
        index=update['update_id']
        msg=update.get('message',{})
        origin=msg.get('chat',{})
        author=msg.get('from',{})
        reply=msg.get('reply_to_message',{})
        if origin.get('type')=='private' and origin.get('id')==chat and author.get('id')==chat:
            row=db.execute("""SELECT m.ticket_id FROM support_delivery d
                JOIN support_messages m ON m.id=d.message_id JOIN support_tickets t ON t.id=m.ticket_id
                WHERE t.status='open' AND d.bot=? AND d.chat=? AND d.telegram_message=?""",
                (bot,chat,reply.get('message_id'))).fetchone()
            text=msg.get('text')
            if row:
                try:
                    text=support.clean(text,2000)
                except ValueError:
                    pass
                else:
                    db.execute("""INSERT OR IGNORE INTO support_messages(ticket_id,role,text,created,update_id,bot)
                                  VALUES(?,'staff',?,?,?,?)""",(row[0],text,int(time.time()),index,bot))
        db.execute("""INSERT INTO support_cursor VALUES(?,?)
                      ON CONFLICT(bot) DO UPDATE SET offset=max(offset,excluded.offset)""",
                   (bot,index+1))


def run():
    try:
        cfg=support_profile.read()
    except (ValueError, OSError, KeyError, TypeError):
        raise RuntimeError('invalid support settings') from None
    if not cfg or not cfg["enabled"]:
        return
    token,chat=cfg['token'],int(cfg['chat'])
    bot=hashlib.sha256(token.split(':')[0].encode()).hexdigest()
    s=support.prepare()
    with s.connect() as db:
        row=db.execute('SELECT offset FROM support_cursor WHERE bot=?',(bot,)).fetchone()
        pending=db.execute("""SELECT m.id,m.text,t.id AS ticket,t.subject FROM support_messages m
            JOIN support_tickets t ON t.id=m.ticket_id
            LEFT JOIN support_delivery d ON d.message_id=m.id
            WHERE m.role='visitor' AND t.status='open' AND d.message_id IS NULL ORDER BY m.id LIMIT 10""").fetchall()
    # Read updates first so a transport/config failure cannot lead to sending.
    updates=api(token,'getUpdates',{'offset':row[0] if row else 0,'limit':50,'timeout':0,'allowed_updates':['message']})
    with s.write() as db:
        apply_updates(db,bot,chat,updates)
    if pending:
        peer=api(token,'getChat',{'chat_id':chat})
        if peer.get('type')!='private' or peer.get('id')!=chat:
            raise RuntimeError('support Telegram requires a private chat')
    for row in pending:
        result=api(token,'sendMessage',{'chat_id':chat,'text':
            'Masi English support · '+row['ticket']+'\n'+row['subject']+'\n\n'+row['text']+
            '\n\nReply to this Telegram message to answer on the website.',
            'link_preview_options':{'is_disabled':True},'protect_content':True})
        with s.write() as db:
            db.execute('INSERT OR IGNORE INTO support_delivery VALUES(?,?,?,?)',(row['id'],chat,result['message_id'],bot))
