"""Host-separated, CSRF protected crypto UI and JSON endpoints."""
from io import BytesIO
import re
from urllib.parse import urlencode
from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import render,redirect
from django.views.decorators.http import require_GET,require_http_methods
from . import web,crypto,crypto_chain
from .student_views import student_session
from .extras import LANGS

def private(response):
    response['X-Robots-Tag']='noindex, nofollow'
    response['Cache-Control']='private, no-store'
    response['Referrer-Policy']='no-referrer'
    return response

@require_GET
def student_page(request):
    if web.panel(request): raise Http404
    lang=request.GET.get('lang','en')
    lang=lang if lang in LANGS else 'en'
    explicit=request.GET.get('order','')
    if not student_session(request):
        # Keep the private order out of the sign-in URL and never trust it for ownership.
        if re.fullmatch(r'[A-Za-z0-9_-]{32}',explicit):
            request.session['masi_crypto_return']=explicit
        else:
            request.session.pop('masi_crypto_return',None)
        return private(redirect('/login?'+urlencode({'next':'crypto','lang':lang})))
    pending=request.session.pop('masi_crypto_return',None)
    if not explicit and isinstance(pending,str) and re.fullmatch(r'[A-Za-z0-9_-]{32}',pending):
        return private(redirect('/crypto?'+urlencode({'order':pending,'lang':lang})))
    return private(render(request,'crypto-student.html',{'signed_in':True}))

@require_GET
@web.guard('teacher')
def owner_page(request):
    if not request.user.is_superuser: return web.fail('forbidden',403)
    return private(render(request,'crypto-owner.html',{'bsc_token':crypto_chain.BSC_TOKEN}))

@require_GET
@web.guard('student')
def student_orders(request):
    s=web.schedule()
    with s.write() as db:
        from . import orders
        orders.expire(db,crypto.clock(s))
        ids=[r[0] for r in db.execute("""SELECT o.id FROM class_orders o
           LEFT JOIN crypto_invoices i ON i.order_id=o.id
           WHERE o.student=? AND (i.order_id IS NOT NULL OR o.state='held')
           ORDER BY o.created DESC LIMIT 100""",(web.student(request),))]
        result=[crypto.status_db(db,pk,web.student(request),settings.PUBLIC_HOST) for pk in ids]
    from . import bsc_pool
    return private(web.reply({'orders':result,'networks':crypto.enabled(s),'bsc_status':bsc_pool.availability_status(s),'server_now':crypto.clock(s)}))

@require_http_methods(['GET','POST'])
@web.guard('student')
def invoice(request,pk):
    s=web.schedule();student=web.student(request);host=settings.PUBLIC_HOST
    if request.method=='GET': return private(web.reply({**crypto.status(s,pk,student,host),'server_now':crypto.clock(s)}))
    d=web.data(request);action=d.get('action')
    if action=='issue' and set(d)=={'action','network'}: out=crypto.issue(s,pk,student,d['network'],host)
    elif action=='prove' and set(d)=={'action','signature'}: out=crypto.prove(s,pk,student,host,d['signature'])
    elif action=='submit' and set(d)=={'action','txid'}: out=crypto.submit(s,pk,student,d['txid'],host)
    else: raise ValueError('invalid action')
    return private(web.reply({**out,'server_now':crypto.clock(s)}))

@require_GET
@web.guard('student')
def qr(request,pk):
    import qrcode
    import qrcode.image.svg
    s=web.schedule()
    with s.connect() as db:
        state=crypto.status_db(db,pk,web.student(request),settings.PUBLIC_HOST)
    inv,order=state['invoice'],state['order']
    if (not inv or order['state']!='held' or order['payment_state']!='pending'
        or inv.get('observed') or crypto.clock(s)>=(inv.get('deadline') or order['expires'])
        or any(c['state']=='checking' for c in state['checks'])):
        return private(HttpResponse(status=404))
    # Address-only QR: wallet compatibility without an unsafe token/chain URI.
    img=qrcode.make(state['invoice']['destination'],image_factory=qrcode.image.svg.SvgPathImage,box_size=6,border=4)
    out=BytesIO();img.save(out)
    return private(HttpResponse(out.getvalue(),content_type='image/svg+xml'))

@require_http_methods(['GET','POST'])
@web.guard('teacher')
def owner_api(request):
    if not request.user.is_superuser: return web.fail('forbidden',403)
    s=web.schedule()
    if request.method=='POST':
        d=web.data(request)
        action=d.pop('action',None)
        try:
            if action=='configure':
                if d.get('network')=='bsc': raise ValueError('use_dedicated_bsc_settings')
                crypto.configure(s,request.user.pk,d)
            elif action=='stage_bsc':
                from . import bsc_pool
                try:
                    bsc_pool.save_draft(s,d)
                except ValueError as exc:
                    code=str(exc)
                    if code not in {'invalid_pool_settings','public_address_required','invalid_or_duplicate_address'}:
                        raise
                    return web.fail(code,400)
            elif action=='pool':
                from . import bsc_pool
                bsc_pool.configure(s,request.user.pk,d)
            elif action=='review' and set(d)=={'id','decision','note'}:
                crypto.review(s,d['id'],request.user.pk,d['decision'],d['note'])
            else: raise ValueError('invalid action')
        except crypto_chain.Unavailable:
            return web.fail('provider_unavailable',503)
    return web.reply(crypto.owner_status(s))
