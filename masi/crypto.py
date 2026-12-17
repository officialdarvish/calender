"""USDT invoices on the existing order engine. No custody or money movement."""
import json
import re
import secrets
from decimal import Decimal
from . import orders, crypto_chain as chain
from .scheduling import Conflict

NETWORKS=('tron','bsc')
TX=re.compile(r'[0-9a-f]{64}\Z')
RECONCILE='on_time_payment_needs_resolution'
UNATTRIBUTED='on_time_transfer_needs_review'

def clock(s): return int(s._now(None))

def latest(db,network):
    return db.execute('SELECT * FROM crypto_config WHERE network=? ORDER BY revision DESC LIMIT 1',(network,)).fetchone()

def configurations(s):
    with s.connect() as db:
        result={}
        for n in NETWORKS:
            row=latest(db,n)
            contract,decimals=chain.TOKENS[n]
            result[n]={'network':n,'revision':row['revision'] if row else 0,'enabled':bool(row and row['enabled']),'destination':row['destination'] if row else '', 'contract':row['contract'] if row else contract,'decimals':decimals,'source':chain.SOURCE[n]}
        return result

def enabled(s):
    from . import bsc_pool
    return (['tron'] if configurations(s)['tron']['enabled'] else [])+(['bsc'] if bsc_pool.available(s) else [])

def configure(s,actor,values):
    if set(values)!={'network','enabled','destination','contract','revision'} or values['network'] not in NETWORKS or type(values['enabled']) is not bool or type(values['revision']) is not int:
        raise ValueError('invalid configuration')
    n=values['network']
    contract,precision=chain.TOKENS[n]
    dest=chain.address(n,values['destination']) if values['destination'] else ''
    if chain.address(n,values['contract'])!=contract or (dest and dest==contract):
        raise ValueError('unsupported_token_or_destination')
    if values['enabled']:
        if not dest: raise ValueError('destination_required')
        if chain.decimals(n,contract,dest)!=precision: raise Conflict('token_precision_mismatch')
    with s.write() as db:
        old=latest(db,n)
        rev=old['revision'] if old else 0
        if rev!=values['revision']: raise Conflict('configuration_changed')
        db.execute('INSERT INTO crypto_config VALUES(?,?,?,?,?,?,?,?)',(n,rev+1,int(values['enabled']),dest,contract,precision,actor,clock(s)))
    return configurations(s)

def challenge(inv,host,expires):
    return ('Masi English wallet ownership only (no transfer or approval)\n'
            'Site: '+host+'\nOrder: '+inv['order_id']+'\nNetwork: '+inv['network']+
            '\nDestination: '+inv['destination']+'\nToken: '+inv['contract']+
            '\nAtomic units: '+inv['units']+'\nExpires (UTC epoch): '+str(expires)+'\nNonce: '+inv['nonce'])

def get_invoice(db,pk):
    return db.execute('SELECT * FROM crypto_invoices WHERE order_id=?',(pk,)).fetchone()

def format_units(units,decimals):
    # No Decimal context rounding on a large 18-digit atomic unit value.
    digits=str(int(units)).zfill(decimals+1)
    return (digits[:-decimals]+'.'+digits[-decimals:]).rstrip('0').rstrip('.')

def status_db(db,pk,student,host):
    from .crypto_store import evidence_metadata
    order=orders.read(db,pk,student)
    inv=get_invoice(db,pk)
    rail=db.execute('SELECT rail FROM order_payment_rail WHERE order_id=?',(pk,)).fetchone()
    if not rail and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paypal_sandbox_orders'").fetchone():
        if db.execute('SELECT 1 FROM paypal_sandbox_orders WHERE local_id=?',(pk,)).fetchone(): rail=('paypal',)
    result={'order':order,'rail':rail[0] if rail else None,'invoice':None,'checks':[],'receipt':None}
    if inv:
        result['receipt']=evidence_metadata(db,pk)
        from . import bsc_pool
        dedicated=bsc_pool.details(db,pk,order)
        result['invoice']={k:inv[k] for k in ('network','revision','destination','contract','decimals','units','created','sender')}
        result['invoice']['amount']=format_units(inv['units'],inv['decimals'])
        result['invoice']['challenge']=challenge(inv,host,order['expires']) if not dedicated and not inv['sender'] and order['state']=='held' else ''
        if dedicated:
            result['invoice'].update(dedicated)
        result['checks']=[dict(r) for r in db.execute("""SELECT id,txid,state,
            CASE WHEN decision='rejected' THEN 'owner_rejected'
                 WHEN decision LIKE 'resolved:%' THEN 'owner_resolved'
                 ELSE reason END AS reason
            FROM crypto_checks WHERE order_id=? ORDER BY id DESC""",(pk,))]
    return result

def status(s,pk,student,host):
    with s.write() as db:
        orders.expire(db,clock(s))
        return status_db(db,pk,student,host)

INVOICE_TTL = 60 * 60

def _start_payment_window(db, order, now):
    # The preliminary checkout hold is shorter. Issuing the first invoice starts
    # a new window, without reviving an expired order or holding a past lesson.
    deadline = min([now + INVOICE_TTL, *(lesson['start'] for lesson in order['lessons'])])
    db.execute("UPDATE class_orders SET expires=? WHERE id=? AND state='held'", (deadline, order['id']))
    return {**order, 'expires': deadline}

def issue(s,pk,student,network,host):
    if network not in NETWORKS: raise ValueError('invalid network')
    with s.write() as db:
        now=clock(s);orders.expire(db,now)
        row=orders.read(db,pk,student)
        old=get_invoice(db,pk)
        if old:
            if old['network']!=network: raise Conflict('payment_method_locked')
            return status_db(db,pk,student,host)
        if row['state']!='held' or row['currency']!='USD': raise Conflict('order_not_held')
        row=_start_payment_window(db,row,now)
        if network=='bsc':
            from . import bsc_pool
            bsc_pool.allocate(s,db,pk,row,now)
            return status_db(db,pk,student,host)
        cfg=latest(db,network)
        if not cfg or not cfg['enabled']: raise Conflict('checkout_disabled')
        orders.lock_rail(db,pk,'crypto:'+network)
        # Exact two-decimal USD tariff, fixed explicit commercial 1 USD = 1 USDT.
        total=Decimal(row['total'])
        if total<=0 or total!=total.quantize(Decimal('.01')): raise ValueError('invalid amount')
        cents=int(total*100)
        units=str(cents*10**(cfg['decimals']-2))
        db.execute('INSERT INTO crypto_invoices(order_id,network,revision,destination,contract,decimals,units,created,nonce) VALUES(?,?,?,?,?,?,?,?,?)',
                   (pk,network,cfg['revision'],cfg['destination'],cfg['contract'],cfg['decimals'],units,now,secrets.token_hex(32)))
        return status_db(db,pk,student,host)

def prove(s,pk,student,host,signature):
    # Recover against an immutable challenge; commit once before the deadline.
    with s.write() as db:
        now=clock(s);orders.expire(db,now)
        row=orders.read(db,pk,student);inv=get_invoice(db,pk)
        if not inv or row['state']!='held' or inv['sender'] or db.execute('SELECT 1 FROM bsc_dedicated WHERE order_id=?',(pk,)).fetchone(): raise Conflict('challenge_unavailable')
        sender=chain.recover(inv['network'],challenge(inv,host,row['expires']),signature)
        if sender==inv['destination']: raise ValueError('invalid sender')
        db.execute('UPDATE crypto_invoices SET sender=?,proved=? WHERE order_id=? AND sender=\'\'',(sender,now,pk))
        return status_db(db,pk,student,host)

def submit(s,pk,student,txid,host):
    if not isinstance(txid,str): raise ValueError('invalid_txid')
    txid=txid.strip().lower().removeprefix('0x')
    if not TX.fullmatch(txid): raise ValueError('invalid_txid')
    with s.write() as db:
        orders.read(db,pk,student)
        if not get_invoice(db,pk): raise Conflict('invoice_required')
        if db.execute('SELECT 1 FROM bsc_dedicated WHERE order_id=?',(pk,)).fetchone(): raise Conflict('automatic_monitoring')
        old=db.execute('SELECT id FROM crypto_checks WHERE order_id=? AND txid=?',(pk,txid)).fetchone()
        if not old:
            if db.execute('SELECT COUNT(*) FROM crypto_checks WHERE order_id=?',(pk,)).fetchone()[0]>=10:
                raise Conflict('submission_limit')
            db.execute('INSERT INTO crypto_checks(order_id,txid,due) VALUES(?,?,?)',(pk,txid,clock(s)))
        return status_db(db,pk,student,host)

def _reason(db,inv,row,evidence,now):
    if evidence.get('state')!='final': return evidence.get('reason','provider_unavailable'),None
    logs=evidence['logs']
    token=[x for x in logs if x['contract']==inv['contract']]
    if not token: return 'wrong_token_or_network',None
    dest=[x for x in token if x['destination']==inv['destination']]
    if not dest: return 'wrong_destination',None
    matches=[x for x in dest if x['units']==inv['units']]
    if len(matches)!=1 or len(dest)!=1:
        if len(dest)==1: return ('underpaid' if int(dest[0]['units'])<int(inv['units']) else 'overpaid'),None
        return 'ambiguous_transfer',None
    item=matches[0]
    if item['sender'] in (inv['destination'],chain.from_raw(inv['network'],bytes(20))):
        return 'invalid_sender',None
    stamp=evidence['stamp']
    if db.execute('SELECT 1 FROM crypto_transfers WHERE network=? AND txid=? AND event_index=?',(inv['network'],evidence['txid'],item['index'])).fetchone():
        return 'transfer_already_used',None
    if row['state']=='confirmed': return 'duplicate_payment',None
    if row['state']=='expired' and inv['network']=='tron' and inv['created']<=stamp<row['expires'] and now>=row['expires']:
        # A finalized transfer can have landed before the deadline even though the
        # worker checked it afterwards. It can never reopen the released hold.
        if inv['sender']!=item['sender'] or inv['proved'] is None or stamp<inv['proved']:
            return UNATTRIBUTED,None
        # Consider overlapping invoices at the transaction time, including those
        # since expired. Treat uncertain ownership conservatively: no exclusive claim.
        candidates=db.execute("""SELECT COUNT(*) FROM crypto_invoices i JOIN class_orders o ON o.id=i.order_id
            WHERE i.network=? AND i.destination=? AND i.contract=? AND i.units=?
            AND i.created<=? AND o.expires>? AND (i.sender='' OR i.sender=?)""",
            (inv['network'],inv['destination'],inv['contract'],inv['units'],stamp,stamp,item['sender'])).fetchone()[0]
        if candidates!=1: return UNATTRIBUTED,None
        return RECONCILE,item
    if row['state']!='held' or not inv['created']<=stamp<row['expires'] or now>=row['expires']:
        return 'late_or_closed_order',None
    if not inv['sender'] or item['sender']!=inv['sender'] or inv['proved'] is None or stamp<inv['proved']:
        other=db.execute("""SELECT 1 FROM crypto_invoices i JOIN class_orders o ON o.id=i.order_id
          WHERE i.order_id<>? AND i.network=? AND i.destination=? AND i.contract=? AND i.units=?
          AND i.sender=? AND i.created<=? AND i.proved<=? AND o.expires>?
          AND o.state='held' AND o.expires>? LIMIT 1""",(inv['order_id'],inv['network'],inv['destination'],inv['contract'],inv['units'],item['sender'],stamp,stamp,stamp,now)).fetchone()
        if other: return 'belongs_to_other_proved_order',None
        return 'sender_not_proved',item
    # Require exactly one eligible open invoice even if another has no proof.
    candidates=db.execute("""SELECT COUNT(*) FROM crypto_invoices i JOIN class_orders o ON o.id=i.order_id
        WHERE i.network=? AND i.destination=? AND i.contract=? AND i.units=?
        AND o.state='held' AND o.expires>? AND i.created<=? AND o.expires>?
        AND (i.sender='' OR i.sender=?)""",(inv['network'],inv['destination'],inv['contract'],inv['units'],now,stamp,stamp,item['sender'])).fetchone()[0]
    if candidates!=1: return 'ambiguous_order',item
    return '',item

def _receipt(db,pk,row,student,inv,item,txid,now):
    from django.contrib.auth import get_user_model
    from . import mail_queue
    u=get_user_model().objects.filter(pk=student,is_active=True,is_staff=False).first()
    if not u or not mail_queue.verified(u): return
    payload={'order':pk,'network':inv['network'],'amount':format_units(inv['units'],inv['decimals']),'txid':txid,'lessons':row['lessons'],'zone':row['zone']}
    if row.get('package'): payload['package']=row['package']
    db.execute('INSERT OR IGNORE INTO crypto_receipts(order_id,user_id,fingerprint,lang,payload,due,stamp) VALUES(?,?,?,?,?,?,?)',
               (pk,u.pk,mail_queue.address(u),row['language'],json.dumps(payload),now,now))

def _reserve_transfer(db,inv,item,evidence):
    # This global event key prevents reuse. In reconciliation, reserving a proof
    # does not mark the order paid, issue credit or send a settlement receipt.
    db.execute('INSERT INTO crypto_transfers VALUES(?,?,?,?,?,?,?)',
               (inv['network'],evidence['txid'],item['index'],inv['order_id'],item['units'],item['sender'],evidence['stamp']))

def _settle(s,db,check,inv,row,item,evidence,actor=None):
    pk=inv['order_id'];now=clock(s)
    student=db.execute('SELECT student FROM class_orders WHERE id=?',(pk,)).fetchone()[0]
    reference=evidence['txid']+':'+str(item['index'])
    _reserve_transfer(db,inv,item,evidence)
    result=orders.settle_locked(s,db,pk,'usdt_'+inv['network'],reference,reference,row['total'],row['currency'],
        actual_payment=(format_units(inv['units'],inv['decimals']),'USDT'))
    if result['state']!='confirmed' or result['payment_state']!='paid': raise Conflict('settlement_not_confirmed')
    _receipt(db,pk,result,student,inv,item,evidence['txid'],now)
    db.execute("UPDATE crypto_checks SET state='confirmed',reason='',evidence=?,checked=?,decision=?,actor=?,decided=? WHERE id=?",
               (json.dumps(evidence),now,'approved' if actor else 'automatic',actor,now,check['id']))

def _apply(s,cid,evidence,actor=None,note=''):
    with s.write() as db:
        now=clock(s);orders.expire(db,now)
        check=db.execute('SELECT * FROM crypto_checks WHERE id=?',(cid,)).fetchone()
        if not check or check['state']=='confirmed' or check['decision'] or check['reason']==RECONCILE: return
        inv=get_invoice(db,check['order_id']);row=orders.read(db,inv['order_id'])
        if db.execute('SELECT 1 FROM bsc_dedicated WHERE order_id=?',(inv['order_id'],)).fetchone(): return
        evidence={**evidence,'txid':check['txid']}
        reason,item=_reason(db,inv,row,evidence,now)
        # Owner may resolve identity ambiguity, never override amount, destination,
        # token, chain, finality, expiration, or the globally consumed transfer key.
        if item and (not reason or (actor and reason in ('sender_not_proved','ambiguous_order'))):
            _settle(s,db,check,inv,row,item,evidence,actor)
            if actor:
                db.execute('UPDATE crypto_checks SET decision=? WHERE id=?',('approved: '+note,cid))
            return
        if reason==RECONCILE and item: _reserve_transfer(db,inv,item,evidence)
        state='checking' if evidence.get('state')=='checking' else 'review'
        if state=='checking' and now>row['expires']+86400:
            state='review';reason='not_found_or_wrong_network'
        db.execute('UPDATE crypto_checks SET state=?,reason=?,evidence=?,checked=?,due=? WHERE id=?',
                   (state,reason,json.dumps(evidence),now,now+60,cid))
        if state=='review' and row['state']!='confirmed':
            db.execute("UPDATE class_orders SET payment_state='review' WHERE id=?",(row['id'],))

def check_one(s,cid,actor=None,note=''):
    with s.connect() as db:
        check=db.execute('SELECT c.*,i.network,i.contract,i.destination,i.decimals FROM crypto_checks c JOIN crypto_invoices i ON i.order_id=c.order_id WHERE c.id=?',(cid,)).fetchone()
    if not check or check['state']=='confirmed' or check['decision'] or check['reason']==RECONCILE: return
    try:
        evidence=chain.inspect(check['network'],check['txid'])
        if evidence.get('state')=='final' and chain.decimals(check['network'],check['contract'],check['destination'])!=check['decimals']:
            evidence={'state':'review','reason':'token_precision_mismatch'}
    except Exception:
        evidence={'state':'checking','reason':'provider_unavailable'}
    _apply(s,cid,evidence,actor,note)

def run(s,limit=2):
    for _ in range(limit):
        with s.write() as db:
            now=clock(s);orders.expire(db,now)
            row=db.execute("SELECT id FROM crypto_checks WHERE state='checking' AND due<=? AND NOT EXISTS(SELECT 1 FROM bsc_dedicated d WHERE d.order_id=crypto_checks.order_id) ORDER BY due,id LIMIT 1",(now,)).fetchone()
            if not row: break
            cid=row['id']
            db.execute('UPDATE crypto_checks SET due=? WHERE id=?',(now+180,cid))
        try: check_one(s,cid)
        except Exception:
            # Failed transaction rolled back; lease permits bounded retry.
            continue

def review(s,cid,actor,action,note):
    if type(cid) is not int or action not in ('approve','reject','retry','resolve') or not isinstance(note,str) or len(note)>500 or (action in ('approve','reject','resolve') and not note.strip()):
        raise ValueError('invalid decision')
    if action in ('reject','resolve'):
        with s.write() as db:
            row=db.execute('SELECT state,decision,reason FROM crypto_checks WHERE id=?',(cid,)).fetchone()
            if not row or row['state']=='confirmed' or row['decision']: raise Conflict('decision_locked')
            if action=='reject' and row['reason']==RECONCILE: raise Conflict('record_resolution_without_booking')
            decision='rejected' if action=='reject' else 'resolved: '+note.strip()
            reason='owner_rejected: '+note.strip() if action=='reject' else row['reason'] if row['reason'] in (RECONCILE,UNATTRIBUTED) else 'owner_resolved'
            db.execute("UPDATE crypto_checks SET state='review',decision=?,actor=?,decided=?,reason=? WHERE id=?",(decision,actor,clock(s),reason,cid))
        return
    if action=='approve':
        with s.connect() as db:
            if db.execute('SELECT 1 FROM crypto_checks c JOIN bsc_dedicated d ON d.order_id=c.order_id WHERE c.id=?',(cid,)).fetchone():
                raise Conflict('dedicated_review_only')
            row=db.execute('SELECT state,decision,reason FROM crypto_checks WHERE id=?',(cid,)).fetchone()
            if not row or row['state']!='review' or row['decision']: raise Conflict('decision_locked')
            if row['reason'] in (RECONCILE,UNATTRIBUTED): raise Conflict('record_resolution_without_booking')
    check_one(s,cid,actor if action=='approve' else None,note.strip())
    if action=='approve':
        with s.connect() as db:
            row=db.execute('SELECT state FROM crypto_checks WHERE id=?',(cid,)).fetchone()
            if not row or row['state']!='confirmed': raise Conflict('approval_not_confirmed')

def owner_status(s):
    from .crypto_store import evidence_metadata
    with s.connect() as db:
        rows=[dict(r) for r in db.execute("""SELECT c.*,i.network,i.destination,i.contract,i.units,i.decimals,o.total,o.currency,o.state AS order_state,o.student
          FROM crypto_checks c JOIN crypto_invoices i ON i.order_id=c.order_id JOIN class_orders o ON o.id=c.order_id ORDER BY c.id DESC LIMIT 100""")]
        for row in rows:
            row['reconcile_only']=row['reason'] in (RECONCILE,UNATTRIBUTED)
            row['reconcile_proved']=row['reason']==RECONCILE
            row['amount']=format_units(row['units'],row['decimals'])
            row['evidence']=json.loads(row['evidence'])
        invoices=[dict(r) for r in db.execute("""SELECT i.order_id,i.network,i.destination,i.contract,i.units,i.decimals,o.state,o.payment_state,o.expires
          FROM crypto_invoices i JOIN class_orders o ON o.id=i.order_id ORDER BY i.created DESC LIMIT 100""")]
        for row in invoices:
            row['amount']=format_units(row['units'],row['decimals'])
            row['receipt']=evidence_metadata(db,row['order_id'])
        history=[dict(r) for r in db.execute('SELECT * FROM crypto_config ORDER BY created DESC,revision DESC LIMIT 100')]
        receipt=[dict(r) for r in db.execute('SELECT state,error,COUNT(*) AS count FROM crypto_receipts GROUP BY state,error')]
    from . import bsc_pool
    return {'configs':configurations(s),'checks':rows,'invoices':invoices,'history':history,'receipts':receipt,'bsc_pool':bsc_pool.owner_status(s)}
