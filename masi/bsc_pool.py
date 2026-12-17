"""Dedicated BSC receiving addresses, never reused. No signing material."""
import json
import os
import secrets
from decimal import Decimal
from . import orders,crypto_chain as chain
from .scheduling import Conflict

HEALTH_TTL=35
GRACE=300
MAX_POOL=1000
MAX_ACTIVE=8

def settings(db):
    row=db.execute('SELECT * FROM bsc_pool_settings WHERE id=1').fetchone()
    return dict(row) if row else {'enabled':0,'revision':0}

def health(db,now):
    row=db.execute('SELECT * FROM bsc_monitor_health WHERE id=1').fetchone()
    return dict(row) if row and row['state']=='ok' and 0<=now-row['stamp']<=HEALTH_TTL else None

def availability(db,now):
    if not settings(db)['enabled']: return 'disabled'
    if not os.environ.get('MASI_BSC_RPC_URL','').strip() or not health(db,now): return 'bsc_monitor_unhealthy'
    if not db.execute('SELECT 1 FROM bsc_pool WHERE order_id IS NULL AND retired=0 LIMIT 1').fetchone(): return 'bsc_pool_empty'
    if db.execute("SELECT COUNT(*) FROM bsc_dedicated d JOIN class_orders o ON o.id=d.order_id WHERE o.state='held' AND o.expires>?",(now,)).fetchone()[0]>=MAX_ACTIVE: return 'bsc_monitor_capacity'
    return 'available'

def availability_status(s):
    with s.connect() as db:
        return availability(db,int(s._now(None)))

def available(s):
    return availability_status(s)=='available'

def owner_status(s):
    with s.connect() as db:
        h=db.execute('SELECT stamp,head,finalized,state,reason FROM bsc_monitor_health WHERE id=1').fetchone()
        rows=[dict(r) for r in db.execute('SELECT address,added,order_id,retired FROM bsc_pool ORDER BY added,address')]
        hist=[dict(r) for r in db.execute('SELECT actor,stamp,action,detail FROM bsc_pool_history ORDER BY id DESC LIMIT 50')]
        return {**settings(db),'rpc_configured':bool(os.environ.get('MASI_BSC_RPC_URL','').strip()),'healthy':bool(health(db,int(s._now(None)))),'health':dict(h) if h else None,'free':sum(r['order_id'] is None and not r['retired'] for r in rows),'used':sum(r['order_id'] is not None for r in rows),'addresses':rows,'history':hist,'draft':draft(db)}

def draft(db):
    row=db.execute('SELECT revision,addresses FROM bsc_address_draft WHERE id=1').fetchone()
    return {'revision':row['revision'],'addresses':json.loads(row['addresses'])} if row else {'revision':0,'addresses':[]}

def save_draft(s,d):
    """Owner-only callers save a replaceable list, never the active pool."""
    if set(d)!={'revision','addresses'} or type(d['revision']) is not int or not isinstance(d['addresses'],list) or len(d['addresses'])>100:
        raise ValueError('invalid_pool_settings')
    addresses=[]
    seen=set()
    for a in d['addresses']:
        if not isinstance(a,str) or not a.startswith('0x') or len(a)!=42:
            raise ValueError('public_address_required')
        try: a=chain.address('bsc',a)
        except ValueError: raise ValueError('public_address_required') from None
        if a==chain.BSC_TOKEN or a in seen: raise ValueError('invalid_or_duplicate_address')
        seen.add(a); addresses.append(a)
    with s.write() as db:
        cfg=draft(db)
        if cfg['revision']!=d['revision']: raise Conflict('configuration_changed')
        for a in addresses:
            if db.execute("SELECT 1 FROM crypto_config WHERE network='bsc' AND lower(destination)=? UNION ALL SELECT 1 FROM crypto_invoices WHERE network='bsc' AND lower(destination)=? UNION ALL SELECT 1 FROM bsc_pool WHERE address=?",(a,a,a)).fetchone():
                raise Conflict('address_already_known')
        db.execute('INSERT INTO bsc_address_draft VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,addresses=excluded.addresses',(cfg['revision']+1,json.dumps(addresses)))

def configure(s,actor,d):
    if set(d)!={'operation','revision','addresses','enabled'} or d['operation'] not in ('add','retire','switch') or type(d['revision']) is not int or type(d['enabled']) is not bool or not isinstance(d['addresses'],list) or len(d['addresses'])>100:
        raise ValueError('invalid_pool_settings')
    op=d['operation']
    if (op=='switch')!= (not d['addresses']): raise ValueError('invalid_pool_settings')
    addresses=[]
    for a in d['addresses']:
        if not isinstance(a,str) or not a.startswith('0x') or len(a)!=42: raise ValueError('public_address_required')
        a=chain.address('bsc',a)
        if a==chain.BSC_TOKEN or a in addresses: raise ValueError('invalid_or_duplicate_address')
        addresses.append(a)
    with s.write() as db:
        now=int(s._now(None)); cfg=settings(db)
        if cfg['revision']!=d['revision']: raise Conflict('configuration_changed')
        if op=='add':
            if db.execute('SELECT COUNT(*) FROM bsc_pool').fetchone()[0]+len(addresses)>MAX_POOL: raise Conflict('pool_limit')
            for a in addresses:
                if db.execute("SELECT 1 FROM crypto_config WHERE network='bsc' AND lower(destination)=? UNION ALL SELECT 1 FROM crypto_invoices WHERE network='bsc' AND lower(destination)=? UNION ALL SELECT 1 FROM bsc_pool WHERE address=?",(a,a,a)).fetchone():
                    raise Conflict('address_already_known')
                db.execute('INSERT INTO bsc_pool(address,actor,added) VALUES(?,?,?)',(a,actor,now))
        elif op=='retire':
            for a in addresses:
                cur=db.execute('UPDATE bsc_pool SET retired=1 WHERE address=? AND order_id IS NULL AND retired=0',(a,))
                if cur.rowcount!=1: raise Conflict('address_not_free')
        elif d['enabled']:
            if not os.environ.get('MASI_BSC_RPC_URL','').strip() or not health(db,now):
                raise Conflict('bsc_monitor_unhealthy')
            if not db.execute('SELECT 1 FROM bsc_pool WHERE order_id IS NULL AND retired=0').fetchone(): raise Conflict('bsc_pool_empty')
        enabled=int(d['enabled']) if op=='switch' else cfg['enabled']
        db.execute('INSERT INTO bsc_pool_settings VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled,revision=excluded.revision',(enabled,cfg['revision']+1))
        db.execute('INSERT INTO bsc_pool_history(actor,stamp,action,detail) VALUES(?,?,?,?)',(actor,now,op,json.dumps(addresses if op!='switch' else {'enabled':bool(enabled)})))

def allocate(s,db,pk,row,now):
    state=availability(db,now)
    if state!='available': raise Conflict('checkout_disabled' if state=='disabled' else state)
    h=health(db,now)
    pool=db.execute('SELECT address FROM bsc_pool WHERE order_id IS NULL AND retired=0 ORDER BY added,address LIMIT 1').fetchone()
    if not pool: raise Conflict('bsc_pool_empty')
    total=Decimal(row['total'])
    if row['currency']!='USD' or total<=0 or total!=total.quantize(Decimal('.01')): raise ValueError('invalid amount')
    units=str(int(total*100)*10**16)
    orders.lock_rail(db,pk,'crypto:bsc')
    address=pool['address']
    # Preserve the existing invoice FK and immutable contract/precision snapshot.
    # This disabled config revision is a historical snapshot, not shared checkout.
    revision=db.execute("SELECT COALESCE(MAX(revision),0)+1 FROM crypto_config WHERE network='bsc'").fetchone()[0]
    db.execute("INSERT INTO crypto_config VALUES('bsc',?,0,?,?,18,0,?)",(revision,address,chain.BSC_TOKEN,now))
    if db.execute('UPDATE bsc_pool SET order_id=? WHERE address=? AND order_id IS NULL AND retired=0',(pk,address)).rowcount!=1: raise Conflict('bsc_pool_empty')
    db.execute("INSERT INTO crypto_invoices(order_id,network,revision,destination,contract,decimals,units,created,nonce) VALUES(?,'bsc',?,?,?,18,?,?,?)",(pk,revision,address,chain.BSC_TOKEN,units,now,secrets.token_hex(32)))
    db.execute('INSERT INTO bsc_dedicated(order_id,address,deadline,cursor,last_scan) VALUES(?,?,?,?,?)',(pk,address,row['expires'],h['finalized']+1,now))

def details(db,pk,order):
    d=db.execute('SELECT * FROM bsc_dedicated WHERE order_id=?',(pk,)).fetchone()
    if not d: return None
    return {'dedicated':True,'deadline':d['deadline'],'grace_until':d['grace_until'],'observed':bool(d['observed'] and order['state']=='held')}
