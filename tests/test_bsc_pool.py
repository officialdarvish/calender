"""Offline RPC fixtures for dedicated-address payments; no real wallets or network."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from masi import bsc_pool as pool,bsc_monitor as monitor,crypto,crypto_chain as chain,orders
from masi.lifecycle import LifecycleSchedule
from masi.scheduling import TEHRAN,Conflict

A='0x'+'11'*20
B='0x'+'22'*20
SENDER='0x'+'33'*20
OTHER='0x'+'44'*20
UNITS=str(10*10**18)

class RPC:
    """Canonical blocks, logs and receipts. Replacing a block models prefinal reorg."""
    def __init__(self,test):
        self.test=test
        self.head=100
        self.final=100
        self.events={}
        self.blocks={}
        self.offline=False
        self.duplicate_logs=False
        self.calls=[]
        self.put(100,[])
    def put(self,n,events,stamp=None,branch=0):
        self.head=max(self.head,n)
        bh='0x'+format(n*10+branch,'064x')
        stamp=int(self.test.time.timestamp()) if stamp is None else stamp
        txs=[]
        for item in events:
            tx='0x'+item['txid'];txs.append(tx)
            self.events[tx]={'transactionHash':tx,'blockNumber':hex(n),'blockHash':bh,'status':'0x1','logs':[{'address':item['contract'],'topics':['0x'+chain.TRANSFER,'0x'+'0'*24+item['sender'][2:],'0x'+'0'*24+item['destination'][2:]],'data':'0x'+format(int(item['units']),'064x'),'transactionHash':tx,'blockNumber':hex(n),'blockHash':bh,'logIndex':hex(item['index']),'removed':False}]}
        self.blocks[n]={'number':hex(n),'hash':bh,'timestamp':hex(stamp),'transactions':txs}
    def call(self,method,params):
        self.calls.append(method)
        if self.offline: raise chain.Unavailable('fixture_offline')
        if method=='eth_chainId': return '0x38'
        if method=='eth_call': return '0x'+format(18,'064x')
        if method=='eth_getBlockByNumber':
            key=params[0]; n=self.head if key=='latest' else self.final if key=='finalized' else int(key,16)
            return self.blocks.get(n)
        if method=='eth_getTransactionReceipt': return self.events.get(params[0])
        if method=='eth_getLogs':
            q=params[0]; dst=q['topics'][2];out=[]
            for n in range(int(q['fromBlock'],16),int(q['toBlock'],16)+1):
                for tx in self.blocks.get(n,{}).get('transactions',[]):
                    out.extend(l for l in self.events[tx]['logs'] if l['topics'][2]==dst)
            return out+out if self.duplicate_logs else out
        raise AssertionError(method)

class DedicatedBSCTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.s=LifecycleSchedule(Path(tmp.name)/'schedule.sqlite3')
        self.time=datetime(2030,1,1,12,tzinfo=TEHRAN)
        self.start=self.time+timedelta(days=2)
        self.s.set_window(self.start,self.start+timedelta(hours=4),True)
        self.s.set_prices({'25':{'amount':'10'},'50':{'amount':'20'}})
        p=patch.object(self.s,'_now',side_effect=lambda supplied: (supplied or self.time).timestamp());p.start();self.addCleanup(p.stop)
        p=patch.dict(os.environ,{'MASI_BSC_RPC_URL':'https://fixture.invalid/never-used'});p.start();self.addCleanup(p.stop)
        self.rpc=RPC(self)
        p=patch.object(chain,'bsc',side_effect=self.rpc.call);p.start();self.addCleanup(p.stop)
        # This test suite needs only the Python standard library. The Django test
        # separately exercises the real verified-address receipt outbox and mailer.
        def receipt(db,pk,row,student,inv,item,txid,now):
            db.execute("INSERT INTO crypto_receipts(order_id,user_id,fingerprint,lang,payload,due,stamp) VALUES(?,1,'fixture','en','{}',?,?)",(pk,now,now))
        p=patch.object(crypto,'_receipt',side_effect=receipt);self.receipt=p.start();self.addCleanup(p.stop)
    def config(self,operation,addresses=None,enabled=False):
        rev=pool.owner_status(self.s)['revision']
        return pool.configure(self.s,1,{'operation':operation,'revision':rev,'addresses':addresses or [],'enabled':enabled})
    def setup_pool(self,addresses=None):
        self.config('add',addresses or [A]);monitor.tick(self.s)
        self.assertTrue(pool.owner_status(self.s)['healthy']);self.config('switch',enabled=True)
    def new(self,who='a',token='x',offset=0):
        return orders.create(self.s,who,token,[{'start':(self.start+timedelta(minutes=offset)).isoformat(),'duration':25,'price_revision':1}],'Asia/Tehran','en')
    def issue(self,o,who='a'):
        return crypto.issue(self.s,o['id'],who,'bsc','masienglish.ir')
    def state(self,o,who='a'):
        return crypto.status(self.s,o['id'],who,'masienglish.ir')
    def event(self,tx='1',units=UNITS,contract=chain.BSC_TOKEN,address=A):
        return {'index':0,'contract':contract,'sender':SENDER,'destination':address,'units':units,'txid':tx*64}
    def count(self,table):
        with self.s.connect() as db:return db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]
    def advance(self,n,events,final=True,stamp=None,branch=0):
        self.rpc.put(n,events,stamp,branch)
        if final:self.rpc.final=n
        monitor.tick(self.s)

    def test_default_offline_and_pool_exhaustion_no_reuse(self):
        self.assertFalse(pool.available(self.s))
        o=self.new()
        self.config('add',[A])
        with self.assertRaisesRegex(Conflict,'bsc_monitor_unhealthy'):self.config('switch',enabled=True)
        monitor.tick(self.s);self.config('switch',enabled=True)
        state=self.issue(o);self.assertEqual(state['invoice']['destination'],A)
        self.assertTrue(state['invoice']['dedicated']);self.assertEqual(state['invoice']['challenge'],'')
        self.assertEqual(self.issue(o)['invoice']['destination'],A)
        with self.assertRaisesRegex(Conflict,'automatic_monitoring'):crypto.submit(self.s,o['id'],'a','1'*64,'masienglish.ir')
        with self.assertRaises(Conflict):crypto.prove(self.s,o['id'],'a','masienglish.ir','invalid')
        self.time+=timedelta(seconds=crypto.INVOICE_TTL+1)
        self.assertEqual(self.state(o)['order']['state'],'expired')
        self.rpc.put(101,[]);self.rpc.final=101;monitor.tick(self.s)
        other=self.new('b','y')
        with self.assertRaisesRegex(Conflict,'bsc_pool_empty'):self.issue(other,'b')
        with self.assertRaisesRegex(Conflict,'address_already_known'):self.config('add',[A])
        self.assertEqual(self.count('bsc_dedicated'),1)

    def test_concurrent_allocation_and_reservation(self):
        self.setup_pool([A])
        o=self.new();other=self.new('b','y',30)
        def run(args):
            who,order=args
            try:return self.issue(order,who)
            except Conflict:return None
        with ThreadPoolExecutor(2) as ex: result=list(ex.map(run,[('a',o),('b',other)]))
        self.assertEqual(sum(r is not None for r in result),1)
        self.assertEqual(self.count('bsc_dedicated'),1)
        with self.assertRaises(Conflict):self.new('c','z')

    def test_success_without_browser_and_duplicate_event(self):
        self.setup_pool()
        o=self.new();self.issue(o)
        self.rpc.duplicate_logs=True
        self.advance(101,[self.event()])
        self.assertEqual(self.state(o)['order']['state'],'confirmed')
        monitor.tick(self.s)
        # Replay the same finalized range as a restart/recovery would.
        with self.s.write() as db:db.execute('UPDATE bsc_dedicated SET cursor=101')
        monitor.tick(self.s)
        self.assertEqual(self.count('bookings'),1)
        self.assertEqual(self.count('crypto_transfers'),1)
        self.assertEqual(self.count('bsc_final_events'),1)
        self.assertEqual(self.count('crypto_receipts'),1)
        self.assertEqual(self.count('admin_events'),2)
        self.assertEqual(self.receipt.call_count,1)
        self.assertIn('eth_getTransactionReceipt',self.rpc.calls)
        self.advance(102,[self.event(tx='2')])
        self.assertEqual(self.state(o)['checks'][0]['reason'],'duplicate_payment')
        self.assertEqual(self.count('bookings'),1)
        self.assertEqual(self.count('crypto_receipts'),1)

    def test_unfinalized_then_final_with_bounded_grace(self):
        self.setup_pool();o=self.new();self.issue(o)
        self.time+=timedelta(seconds=crypto.INVOICE_TTL-10)
        # Fresh head and finality timestamps, with receipt initially unfinalized.
        self.rpc.put(100,[])
        stamp=int(self.time.timestamp())
        self.advance(101,[self.event()],final=False)
        state=self.state(o);self.assertTrue(state['invoice']['observed'])
        self.assertEqual(state['order']['expires'],int(self.time.timestamp())+10+pool.GRACE)
        self.assertEqual(self.count('bookings'),0);self.assertEqual(self.count('admin_events'),0)
        self.time+=timedelta(seconds=30)
        self.rpc.final=101;self.rpc.put(102,[])
        monitor.tick(self.s)
        self.assertEqual(self.state(o)['order']['state'],'confirmed')
        self.assertEqual(self.count('bookings'),1)

    def test_preplanned_skipped_package_can_enter_finality_grace(self):
        self.setup_pool()
        o=self.new()
        with self.s.write() as db:
            db.execute("DELETE FROM order_lessons WHERE order_id=?",(o['id'],))
        invoice=self.issue(o)['invoice']
        self.assertEqual(invoice['deadline'],invoice['created']+3600)
        self.advance(101,[self.event()],final=False)
        state=self.state(o)
        self.assertTrue(state['invoice']['observed'])
        self.assertEqual(state['invoice']['grace_until'],invoice['deadline']+pool.GRACE)

    def test_reorg_before_finality_never_settles_old_event(self):
        self.setup_pool();o=self.new();self.issue(o)
        self.advance(101,[self.event()],final=False)
        first=self.state(o)
        self.assertTrue(first['invoice']['observed'])
        self.advance(101,[],final=True,branch=1)
        second=self.state(o)
        self.assertFalse(second['invoice']['observed'])
        self.assertEqual(second['invoice']['grace_until'],first['invoice']['grace_until'])
        self.assertEqual(self.count('bookings'),0)
        self.assertEqual(self.count('crypto_transfers'),0)
        self.advance(102,[self.event(tx='2')])
        self.assertEqual(self.state(o)['order']['state'],'confirmed')
        self.assertEqual(self.count('bookings'),1)

    def test_rpc_outage_cursor_persists_then_backfill(self):
        self.setup_pool([A,B]);o=self.new();self.issue(o)
        self.rpc.put(101,[self.event()]);self.rpc.final=101
        self.rpc.offline=True;monitor.tick(self.s)
        self.assertFalse(pool.owner_status(self.s)['healthy'])
        with self.s.connect() as db:self.assertEqual(db.execute('SELECT cursor FROM bsc_dedicated').fetchone()[0],101)
        other=self.new('b','y',30)
        with self.assertRaisesRegex(Conflict,'bsc_monitor_unhealthy'):self.issue(other,'b')
        self.rpc.offline=False;monitor.tick(self.s)
        self.assertEqual(self.state(o)['order']['state'],'confirmed')
        self.assertTrue(pool.owner_status(self.s)['healthy'])

    def test_partial_excess_and_wrong_token_review(self):
        for i,(units,contract,reason) in enumerate(((str(int(UNITS)-1),chain.BSC_TOKEN,'underpaid'),(str(int(UNITS)+1),chain.BSC_TOKEN,'overpaid'),(UNITS,OTHER,'wrong_token_or_network'))):
            address='0x'+format(i+1000,'040x')
            if i==0:self.setup_pool([address])
            else:self.config('add',[address]);monitor.tick(self.s)
            o=self.new('a',str(i),i*30);self.issue(o)
            self.advance(101+i,[self.event(tx=str(i+1),units=units,contract=contract,address=address)])
            status=self.state(o)
            self.assertEqual(status['order']['payment_state'],'review')
            self.assertEqual(status['checks'][0]['reason'],reason)
        self.assertEqual(self.count('bookings'),0)
        self.assertEqual(self.count('crypto_receipts'),0)
        self.assertEqual(self.count('admin_events'),0)

    def test_expired_payment_with_competing_booking_stays_review(self):
        self.setup_pool();o=self.new();self.issue(o)
        self.time+=timedelta(seconds=crypto.INVOICE_TTL+1)
        self.assertEqual(self.state(o)['order']['state'],'expired')
        other=self.new('b','y')
        orders.settle_verified(self.s,other['id'],'fixture','e','r','10','USD',now=self.time)
        self.rpc.put(100,[])
        self.advance(101,[self.event()])
        status=self.state(o)
        self.assertEqual(status['order']['state'],'expired')
        self.assertEqual(status['checks'][0]['reason'],'late_or_closed_order')
        self.assertEqual(self.count('bookings'),1)
        self.assertEqual(self.count('crypto_receipts'),0)

    def test_receipt_mismatch_cannot_advance_final_cursor(self):
        self.setup_pool();o=self.new();self.issue(o)
        self.rpc.put(101,[self.event()]);self.rpc.final=101
        receipt=self.rpc.events['0x'+'1'*64]
        receipt['status']='0x0'
        monitor.tick(self.s)
        self.assertFalse(pool.owner_status(self.s)['healthy'])
        self.assertEqual(self.count('bookings'),0)
        with self.s.connect() as db:self.assertEqual(db.execute('SELECT cursor FROM bsc_dedicated').fetchone()[0],101)
        receipt['status']='0x1'
        monitor.tick(self.s)
        self.assertEqual(self.state(o)['order']['state'],'confirmed')

if __name__=='__main__':unittest.main()
