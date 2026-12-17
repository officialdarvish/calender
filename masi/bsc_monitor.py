"""Server-side BSC polling. Provisional logs never settle orders.
Final cursor advances only after independent canonical receipt verification.
All money/hold changes use Schedule.write and the existing crypto settlement.
"""
import os
from . import bsc_pool as pool,crypto_chain as chain,crypto,orders

BATCH=64
HISTORY_BATCH=256
MAX_LAG=120

def now(s): return int(s._now(None))

def heads(s):
    if not os.environ.get('MASI_BSC_RPC_URL','').strip(): raise chain.Unavailable('rpc_not_configured')
    if chain.quantity(chain.bsc('eth_chainId',[]))!=56: raise chain.Unavailable('wrong_chain')
    head=chain.bsc('eth_getBlockByNumber',['latest',False])
    final=chain.bsc('eth_getBlockByNumber',['finalized',False])
    h,f=chain.quantity(head['number']),chain.quantity(final['number'])
    stamp=now(s)
    if f>h or h-f>MAX_LAG or not 0<=stamp-chain.quantity(head['timestamp'])<=60 or not 0<=stamp-chain.quantity(final['timestamp'])<=120:
        raise chain.Unavailable('stale_chain')
    if chain.decimals('bsc',chain.BSC_TOKEN,'')!=18: raise chain.Unavailable('token_precision_mismatch')
    return h,f

def logs(address,start,end):
    if end<start: return []
    # Topic-only query catches other ERC20 Transfer tokens too. Unsupported RPC
    # fails closed instead of silently filtering out wrong-token deposits.
    data=chain.bsc('eth_getLogs',[{'fromBlock':hex(start),'toBlock':hex(end),'topics':['0x'+chain.TRANSFER,None,'0x'+'0'*24+address[2:]]}])
    if not isinstance(data,list): raise chain.Unavailable('invalid_logs')
    out={}
    for log in data:
        if log.get('removed'): raise chain.Unavailable('chain_changed')
        height=chain.quantity(log['blockNumber'])
        if not start<=height<=end: raise chain.Unavailable('invalid_logs')
        item=chain.log_entry('bsc',log,chain.quantity(log['logIndex']))
        # ERC721 also uses Transfer with four topics; it is not an ERC20 payment.
        if item is None and len(log.get('topics',[]))==4: continue
        if not item or item['destination']!=address: raise chain.Unavailable('invalid_logs')
        item.update(txid=chain.hexbytes(log['transactionHash'],32).hex(),block=height,block_hash='0x'+chain.hexbytes(log['blockHash'],32).hex())
        key=(item['txid'],item['index'])
        if key in out and out[key]!=item:
            raise chain.Unavailable('inconsistent_duplicate_log')
        out[key]=item
    return sorted(out.values(),key=lambda x:(x['block'],x['index']))

def canonical(item):
    block=chain.bsc('eth_getBlockByNumber',[hex(item['block']),False])
    if not block or block['hash'].lower()!=item['block_hash']: raise chain.Unavailable('chain_changed')
    return chain.quantity(block['timestamp'])

def mark_seen(s,pk,item,stamp):
    with s.write() as db:
        t=now(s);orders.expire(db,t)
        d=db.execute('SELECT * FROM bsc_dedicated WHERE order_id=?',(pk,)).fetchone()
        inv=crypto.get_invoice(db,pk);row=orders.read(db,pk)
        if row['state']!='held' or t>=row['expires'] or not inv['created']<=stamp<d['deadline'] or stamp>t or item['contract']!=inv['contract'] or item['units']!=inv['units'] or item['sender'] in (inv['destination'],chain.from_raw('bsc',bytes(20))):
            return
        if not d['grace_until']:
            if t>=d['deadline']: return
            until=min([d['deadline']+pool.GRACE, *(l['start'] for l in row['lessons'])])
            db.execute('UPDATE class_orders SET expires=? WHERE id=? AND state=\'held\'',(until,pk))
            db.execute('UPDATE bsc_dedicated SET grace_until=? WHERE order_id=?',(until,pk))
        db.execute('UPDATE bsc_dedicated SET observed=1,seen_tx=?,seen_index=?,seen_block=? WHERE order_id=?',(item['txid'],item['index'],item['block_hash'],pk))

def final_evidence(item):
    e=chain.inspect('bsc',item['txid'])
    if e.get('state')!='final' or e.get('block')!=item['block'] or e.get('block_hash')!=item['block_hash']:
        raise chain.Unavailable('receipt_not_canonical')
    same=[x for x in e['logs'] if x['index']==item['index']]
    if len(same)!=1 or any(same[0][k]!=item[k] for k in ('contract','sender','destination','units')):
        raise chain.Unavailable('receipt_mismatch')
    return e

def record_final(s,db,pk,item,e,other_deposits=False):
    if db.execute('SELECT 1 FROM bsc_final_events WHERE txid=? AND log_index=?',(item['txid'],item['index'])).fetchone(): return
    t=now(s);orders.expire(db,t)
    d=db.execute('SELECT * FROM bsc_dedicated WHERE order_id=?',(pk,)).fetchone()
    inv=crypto.get_invoice(db,pk);row=orders.read(db,pk)
    stamp=e['stamp'];reason=''
    if item['contract']!=inv['contract']: reason='wrong_token_or_network'
    elif item['units']!=inv['units']: reason='underpaid' if int(item['units'])<int(inv['units']) else 'overpaid'
    elif item['sender'] in (inv['destination'],chain.from_raw('bsc',bytes(20))): reason='invalid_sender'
    elif row['state']=='confirmed': reason='duplicate_payment'
    elif not inv['created']<=stamp<d['deadline'] or row['state']!='held' or t>=row['expires']: reason='late_or_closed_order'
    elif other_deposits or db.execute('SELECT 1 FROM bsc_final_events WHERE order_id=? AND contract=? AND CAST(units AS TEXT)<>\'0\'',(pk,inv['contract'])).fetchone(): reason='ambiguous_transfer'
    elif sum(x['contract']==inv['contract'] and x['destination']==inv['destination'] for x in e['logs'])!=1: reason='ambiguous_transfer'
    elif db.execute("SELECT 1 FROM crypto_transfers WHERE network='bsc' AND txid=? AND event_index=?",(item['txid'],item['index'])).fetchone(): reason='transfer_already_used'
    else:
        for lesson in row['lessons']:
            if lesson['start']<=t or db.execute('SELECT 1 FROM bookings WHERE cancelled=0 AND start<? AND start+duration*60>?',(lesson['start']+lesson['duration']*60,lesson['start'])).fetchone() or orders.occupied(db,lesson['start'],lesson['duration'],t,ignore_order=pk):
                reason='slot_lost';break
    db.execute('INSERT INTO bsc_final_events VALUES(?,?,?,?,?,?,?)',(item['txid'],item['index'],pk,item['contract'],item['units'],stamp,reason))
    db.execute("INSERT OR IGNORE INTO crypto_checks(order_id,txid,due) VALUES(?,?,?)",(pk,item['txid'],t))
    check=db.execute('SELECT * FROM crypto_checks WHERE order_id=? AND txid=?',(pk,item['txid'])).fetchone()
    evidence={**e,'txid':item['txid']}
    if not reason and not check['decision']:
        crypto._settle(s,db,check,inv,row,item,evidence)
    else:
        import json
        if check['state']!='confirmed' and not check['decision']:
            db.execute("UPDATE crypto_checks SET state='review',reason=?,evidence=?,checked=? WHERE id=?",(reason or 'owner_reviewed',json.dumps(evidence),t,check['id']))
        if row['state']!='confirmed': db.execute("UPDATE class_orders SET payment_state='review' WHERE id=?",(pk,))

def scan(s,pk,h,f):
    with s.connect() as db:
        d=db.execute('SELECT * FROM bsc_dedicated WHERE order_id=?',(pk,)).fetchone()
        inv=crypto.get_invoice(db,pk)
        cursor=d['cursor'];address=d['address'];row=orders.read(db,pk)
        active=row['state']=='held' and row['expires']>now(s)
    # Fast unfinalized window. A reorg changes only provisional observation;
    # grace is never renewed and the finalized cursor is never advanced here.
    start=max(cursor,f+1)
    provisional=logs(address,start,min(h,start+BATCH-1)) if active else []
    seen=False
    for item in provisional:
        if item['contract']==inv['contract'] and item['units']==inv['units']:
            stamp=canonical(item)
            mark_seen(s,pk,item,stamp)
            seen=True
    # Backfill finalized ranges, including after RPC outages and closed tabs.
    end=min(f,cursor+(BATCH if active else HISTORY_BATCH)-1)
    verified=[]
    if end>=cursor:
        for item in logs(address,cursor,end):
            verified.append((item,final_evidence(item)))
    with s.write() as db:
        current=db.execute('SELECT cursor,seen_tx,seen_index,seen_block FROM bsc_dedicated WHERE order_id=?',(pk,)).fetchone()
        if current['cursor']!=cursor: return
        deposits=[i for i,e in verified if i['contract']==inv['contract'] and int(i['units'])>0]
        for item,e in verified:
            record_final(s,db,pk,item,e,other_deposits=len(deposits)>1)
        if end>=cursor:
            db.execute('UPDATE bsc_dedicated SET cursor=? WHERE order_id=?',(end+1,pk))
        if active and not seen and (h<start or h<=start+BATCH-1):
            db.execute('UPDATE bsc_dedicated SET observed=0 WHERE order_id=?',(pk,))
        db.execute('UPDATE bsc_dedicated SET last_scan=? WHERE order_id=?',(now(s),pk))

def tick(s):
    # Legacy shared TRON/BSC checks remain on the existing verifier.
    # Dedicated scans never depend on SMTP or a browser session.
    with s.connect() as db:
        want=bool(db.execute('SELECT 1 FROM bsc_pool LIMIT 1').fetchone())
    if not want: return
    h=f=0
    started=now(s)
    try:
        h,f=heads(s)
        # Probe topic query capability even before the first invoice.
        with s.connect() as db:
            probe=db.execute('SELECT address FROM bsc_pool ORDER BY added,address LIMIT 1').fetchone()[0]
            active=[r[0] for r in db.execute("SELECT d.order_id FROM bsc_dedicated d JOIN class_orders o ON o.id=d.order_id WHERE o.state='held' AND o.expires>? ORDER BY d.last_scan,d.order_id",(started,))]
            historical=[r[0] for r in db.execute("SELECT d.order_id FROM bsc_dedicated d JOIN class_orders o ON o.id=d.order_id WHERE o.state<>'held' OR o.expires<=? ORDER BY d.last_scan,d.order_id LIMIT 2",(started,))]
        logs(probe,f,f)
        failed=False
        for pk in active+historical:
            if now(s)-started>25: break
            try: scan(s,pk,h,f)
            except Exception:
                failed=True
                # Rotate a failed historical address without advancing its cursor.
                with s.write() as db:
                    db.execute('UPDATE bsc_dedicated SET last_scan=? WHERE order_id=?',(now(s),pk))
        with s.write() as db:
            lag=db.execute("SELECT 1 FROM bsc_dedicated d JOIN class_orders o ON o.id=d.order_id WHERE o.state='held' AND o.expires>? AND (d.cursor<? OR d.last_scan<?) LIMIT 1",(now(s),f-MAX_LAG,started-pool.HEALTH_TTL)).fetchone()
            state,reason=('error','rpc_or_scan_unavailable') if failed else ('error','scanner_backlog') if lag else ('ok','')
            db.execute('INSERT OR REPLACE INTO bsc_monitor_health VALUES(1,?,?,?,?,?)',(started,h,f,state,reason))
    except Exception:
        # Never log provider URLs, credentials or arbitrary exception messages.
        with s.write() as db:
            db.execute('INSERT OR REPLACE INTO bsc_monitor_health VALUES(1,?,?,?,?,?)',(now(s),h,f,'error','rpc_or_scan_unavailable'))
