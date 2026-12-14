"""Sandbox-only PayPal Orders v2 adapter. Live base URLs are deliberately unsupported."""
import base64
import hashlib
import json
import os
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from . import orders
from .scheduling import Conflict

BASE='https://api-m.sandbox.paypal.com'
DDL="""
CREATE TABLE IF NOT EXISTS paypal_sandbox_orders(
 local_id TEXT PRIMARY KEY REFERENCES class_orders(id),
 provider_id TEXT NOT NULL UNIQUE,
 approval_url TEXT NOT NULL);
"""
def enabled():
    return os.environ.get('MASI_PAYPAL_SANDBOX_ENABLED')=='1' and os.environ.get('MASI_ORDER_HOLDS_ENABLED')=='1'
def configured():
    return enabled() and all(os.environ.get('MASI_PAYPAL_'+k,'').strip() for k in ('CLIENT_ID','CLIENT_SECRET','MERCHANT_ID','WEBHOOK_ID'))

def supports_amount(amount,currency):
    return currency in ('EUR','USD','GBP') and amount==amount.quantize(Decimal('.01'))

def config():
    if not enabled():
        raise PermissionError('sandbox disabled')
    cfg={k:os.environ.get('MASI_PAYPAL_'+k,'') for k in ('CLIENT_ID','CLIENT_SECRET','MERCHANT_ID','WEBHOOK_ID')}
    if not all(cfg.values()):
        raise PermissionError('sandbox configuration incomplete')
    return cfg
def request(path,body=None,*,auth=None,form=False,request_id=None):
    if not path.startswith('/') or path.startswith('//'):
        raise ValueError('invalid API path')
    headers={'Accept':'application/json'}
    if auth:
        headers['Authorization']=auth
    if request_id:
        headers['PayPal-Request-Id']=request_id
    raw=None
    if body is not None:
        headers['Content-Type']='application/x-www-form-urlencoded' if form else 'application/json'
        raw=body if form else json.dumps(body,separators=(',',':')).encode()
    req=Request(BASE+path,data=raw,headers=headers)
    # No redirect supplied by a remote API response may receive credentials.
    from urllib.request import build_opener, HTTPRedirectHandler
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*a,**kw):
            return None
    with build_opener(NoRedirect()).open(req,timeout=15) as response:
        return json.loads(response.read(1024*1024))
def token(cfg):
    raw=base64.b64encode((cfg['CLIENT_ID']+':'+cfg['CLIENT_SECRET']).encode()).decode()
    return 'Bearer '+request('/v1/oauth2/token',b'grant_type=client_credentials',auth='Basic '+raw,form=True)['access_token']
def safe_id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value):
        raise ValueError('invalid provider ID')
    return value
def request_key(pk,operation):
    return hashlib.sha256((pk+':'+operation).encode()).hexdigest()[:36]
def initialize(s):
    with s.connect() as db:
        db.executescript(DDL)
def mapped(s,pk):
    initialize(s)
    with s.connect() as db:
        row=db.execute('SELECT * FROM paypal_sandbox_orders WHERE local_id=?',(pk,)).fetchone()
        return dict(row) if row else None
def local_for(s,remote):
    initialize(s)
    with s.connect() as db:
        row=db.execute('SELECT local_id FROM paypal_sandbox_orders WHERE provider_id=?',(remote,)).fetchone()
        return row['local_id'] if row else None
def approval_url(payload):
    for link in payload.get('links',[]):
        if link.get('rel') in ('approve','payer-action'):
            url=link.get('href','')
            p=urlsplit(url)
            if p.scheme=='https' and p.hostname=='www.sandbox.paypal.com' and not p.username and not p.password and p.port in (None,443):
                return url
    raise ValueError('sandbox approval link missing')
def validate_order(payload,local,merchant,remote):
    if payload.get('id')!=remote or payload.get('intent')!='CAPTURE':
        raise ValueError('provider order mismatch')
    units=payload.get('purchase_units',[])
    if len(units)!=1:
        raise ValueError('unexpected purchase units')
    unit=units[0]
    if unit.get('custom_id')!=local['id'] or unit.get('payee',{}).get('merchant_id')!=merchant:
        raise ValueError('merchant or invoice mismatch')
    q=unit.get('amount',{})
    try:
        exact=Decimal(q.get('value','NaN'))==Decimal(local['total'])
    except (InvalidOperation,TypeError,ValueError):
        exact=False
    if q.get('currency_code')!=local['currency'] or not exact:
        raise ValueError('order amount mismatch')
    return unit
def create(s,student,pk,public_host):
    cfg=config()
    local=orders.get(s,student,pk)
    if local['state']!='held':
        raise Conflict('order not held')
    # Sandbox supports only explicitly selected two-decimal currencies in this candidate.
    if local['currency'] not in ('EUR','USD','GBP'):
        raise ValueError('unsupported sandbox currency')
    amount=Decimal(local['total'])
    if amount!=amount.quantize(Decimal('.01')):
        raise ValueError('unsupported currency precision')
    # Lock payment rail before contacting the remote service, including concurrent creates.
    with s.write() as db:
        orders.expire(db,int(s._now(None)))
        if orders.read(db,pk,student)['state']!='held':
            raise Conflict('order not held')
        orders.lock_rail(db,pk,'paypal')
    existing=mapped(s,pk)
    if existing:
        return {'approval_url':existing['approval_url'],'provider_order':existing['provider_id'],'sandbox':True}
    auth=token(cfg)
    payload=request('/v2/checkout/orders',{'intent':'CAPTURE','purchase_units':[{'custom_id':pk,'invoice_id':pk,'amount':{'currency_code':local['currency'],'value':format(amount,'.2f')},'payee':{'merchant_id':cfg['MERCHANT_ID']}}],
      'payment_source':{'paypal':{'experience_context':{'shipping_preference':'NO_SHIPPING','user_action':'PAY_NOW','return_url':'https://'+public_host+'/book?paypal_return='+pk,'cancel_url':'https://'+public_host+'/book?paypal_cancel='+pk}}}},auth=auth,request_id=request_key(pk,'create'))
    remote=safe_id(payload['id'])
    url=approval_url(payload)
    validate_order(request('/v2/checkout/orders/'+remote,auth=auth),local,cfg['MERCHANT_ID'],remote)
    with s.write() as db:
        orders.expire(db,int(s._now(None)))
        row=orders.read(db,pk,student)
        if row['state']!='held':
            raise Conflict('order not held')
        db.execute('INSERT OR IGNORE INTO paypal_sandbox_orders VALUES(?,?,?)',(pk,remote,url))
        stored=db.execute('SELECT provider_id FROM paypal_sandbox_orders WHERE local_id=?',(pk,)).fetchone()
        if not stored or stored['provider_id']!=remote:
            raise Conflict('provider order mismatch')
    return {'approval_url':url,'provider_order':remote,'sandbox':True}
def settle_payload(s,local,payload,remote,merchant,*,event_id=None,expected_capture=None):
    unit=validate_order(payload,local,merchant,remote)
    captures=unit.get('payments',{}).get('captures',[])
    if len(captures)!=1:
        raise ValueError('unexpected capture count')
    cap=captures[0]
    reference=safe_id(cap['id'])
    if expected_capture and reference!=expected_capture:
        raise ValueError('capture mismatch')
    status=cap.get('status')
    if status not in ('COMPLETED','DECLINED','FAILED'):
        return local
    # A provider-confirmed capture must also identify this purchase unit and
    # be final. Partial amounts are sent to manual review by the ledger.
    incomplete=status=='COMPLETED' and (cap.get('final_capture') is not True or payload.get('status')!='COMPLETED')
    amount=cap.get('amount',{})
    return orders.settle_verified(s,local['id'],'paypal',event_id or 'capture:'+reference+':'+status,
      reference,amount.get('value',''),amount.get('currency_code',''),success=status=='COMPLETED',force_review=incomplete)
def capture(s,student,pk):
    cfg=config()
    local=orders.get(s,student,pk)
    mapping=mapped(s,pk)
    if not mapping:
        raise PermissionError('provider order unavailable')
    remote=mapping['provider_id']
    auth=token(cfg)
    payload=request('/v2/checkout/orders/'+remote,auth=auth)
    validate_order(payload,local,cfg['MERCHANT_ID'],remote)
    if payload.get('status')=='APPROVED' and local['state']=='held':
        # Recheck hold immediately before sending a capture request.
        if orders.get(s,student,pk)['state']!='held':
            raise Conflict('order not held')
        request('/v2/checkout/orders/'+remote+'/capture',{},auth=auth,request_id=request_key(pk,'capture'))
        payload=request('/v2/checkout/orders/'+remote,auth=auth)
    if payload.get('status')=='COMPLETED':
        return settle_payload(s,local,payload,remote,cfg['MERCHANT_ID'])
    return orders.get(s,student,pk)
def webhook(s,event,headers):
    cfg=config()
    auth=token(cfg)
    fields={'auth_algo':'PAYPAL-AUTH-ALGO','cert_url':'PAYPAL-CERT-URL','transmission_id':'PAYPAL-TRANSMISSION-ID','transmission_sig':'PAYPAL-TRANSMISSION-SIG','transmission_time':'PAYPAL-TRANSMISSION-TIME'}
    proof={k:headers.get(v,'') for k,v in fields.items()}
    if not all(proof.values()):
        raise PermissionError('webhook signature missing')
    proof.update(webhook_id=cfg['WEBHOOK_ID'],webhook_event=event)
    if request('/v1/notifications/verify-webhook-signature',proof,auth=auth).get('verification_status')!='SUCCESS':
        raise PermissionError('invalid webhook signature')
    if event.get('event_type') not in ('PAYMENT.CAPTURE.COMPLETED','PAYMENT.CAPTURE.DENIED','PAYMENT.CAPTURE.DECLINED'):
        return None
    resource=event['resource']
    remote=safe_id(resource['supplementary_data']['related_ids']['order_id'])
    pk=local_for(s,remote)
    if not pk:
        raise PermissionError('unknown provider order')
    local=orders.get(s,None,pk)
    payload=request('/v2/checkout/orders/'+remote,auth=auth)
    return settle_payload(s,local,payload,remote,cfg['MERCHANT_ID'],event_id=safe_id(event['id']),expected_capture=safe_id(resource['id']))
