"""Teacher support inbox and separate Telegram transport settings."""
import time

from django.shortcuts import render, redirect
from django.views.decorators.http import require_http_methods
from . import support, support_profile, web

@require_http_methods(['GET','POST'])
@web.guard('teacher')
def center(request):
    if not request.user.is_superuser:
        return web.fail('forbidden',403)
    s=support.prepare()
    selected=request.GET.get('ticket','')
    error=''
    tested=False
    try:
        cfg=support_profile.read()
    except (ValueError, OSError, KeyError, TypeError):
        cfg=None
        error='support_settings_unavailable'
    if request.method=='POST':
        action=request.POST.get('action')
        selected=request.POST.get('ticket_id','')
        try:
            if action=='settings':
                support_profile.write(request.POST.get('telegram_token','').strip() or (cfg or {}).get('token',''),
                                      request.POST.get('telegram_chat_id',''), request.POST.get('telegram_enabled')=='on')
                return redirect('/teacher/support/')
            if action=='test' and cfg:
                from .support_tick import api
                bot=api(cfg['token'],'getMe',{})
                peer=api(cfg['token'],'getChat',{'chat_id':int(cfg['chat'])})
                tested=bool(bot.get('is_bot') and peer.get('type')=='private' and peer.get('id')==int(cfg['chat']))
                if not tested: raise ValueError('invalid bot')
            elif action in ('reply','close'):
                with s.write() as db:
                    ticket=db.execute('SELECT status FROM support_tickets WHERE id=?',(selected,)).fetchone()
                    if not ticket:
                        return web.fail('not_found',404)
                    if action=='close':
                        db.execute("UPDATE support_tickets SET status='closed' WHERE id=?",(selected,))
                    elif ticket['status']=='open':
                        body=support.clean(request.POST.get('body'),2000)
                        db.execute("INSERT INTO support_messages(ticket_id,role,text,created) VALUES(?,'staff',?,?)",
                                   (selected,body,int(time.time())))
                    else:
                        raise ValueError('closed')
                return redirect('/teacher/support/?ticket='+selected)
            else:
                raise ValueError('invalid')
        except (ValueError, RuntimeError, OSError):
            error='support_action_failed'
    with s.connect() as db:
        tickets=[dict(t) for t in db.execute("SELECT id,subject,created,status,name,email FROM support_tickets ORDER BY status='open' DESC,created DESC LIMIT 100")]
        row=db.execute('SELECT id,subject,created,status,name,email FROM support_tickets WHERE id=?',(selected,)).fetchone()
        ticket=dict(row) if row else None
        messages=[dict(m) for m in reversed(db.execute('SELECT id,role,text,created FROM support_messages WHERE ticket_id=? ORDER BY id DESC LIMIT 100',(selected,)).fetchall())] if ticket else []
        counts={'open':0,'closed':0,**dict(db.execute('SELECT status,count(*) FROM support_tickets GROUP BY status').fetchall())}
        counts['total']=counts['open']+counts['closed']
    from datetime import datetime, timezone
    for message in messages:
        message['created_label']=datetime.fromtimestamp(message['created'],timezone.utc)
    response=render(request,'support-center.html',dict(tickets=tickets,ticket=ticket,messages=messages,
                       counts=counts,telegram_configured=bool(cfg), telegram_enabled=bool((cfg or {}).get('enabled')),telegram_chat_id=(cfg or {}).get('chat',''),
                       error=error,tested=tested))
    response['Cache-Control']='private, no-store'
    response['X-Robots-Tag']='noindex, nofollow'
    return response
