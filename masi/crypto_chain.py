"""Read-only mainnet receipt adapters. No signer, withdrawal or private wallet keys."""
import hashlib
import json
import os
import re
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

TRON_TOKEN='TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t'
BSC_TOKEN='0x55d398326f99059ff775485246999027b3197955'
TOKENS={'tron':(TRON_TOKEN,6),'bsc':(BSC_TOKEN,18)}
SOURCE={'tron':'TronGrid / solidified receipts','bsc':'BSC JSON-RPC / finalized blocks'}
ALPHABET='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
TRANSFER='ddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
HEX=re.compile(r'[0-9a-fA-F]+\Z')

class Unavailable(Exception):
    pass

def hexbytes(value,length):
    if not isinstance(value,str):
        raise ValueError('invalid hex')
    value=value.removeprefix('0x')
    if len(value)!=length*2 or not HEX.fullmatch(value):
        raise ValueError('invalid hex')
    return bytes.fromhex(value)

def checksum(raw):
    return hashlib.sha256(hashlib.sha256(raw).digest()).digest()[:4]

def tron_encode(raw):
    raw=b'\x41'+raw
    n=int.from_bytes(raw+checksum(raw),'big')
    text=''
    while n:
        n,r=divmod(n,58)
        text=ALPHABET[r]+text
    return text

def address(network,value):
    if network=='bsc':
        raw=hexbytes(value,20)
        if not any(raw): raise ValueError('zero address')
        return '0x'+raw.hex()
    if network!='tron' or not isinstance(value,str) or len(value)!=34 or not value.startswith('T'):
        raise ValueError('invalid TRON address')
    n=0
    for ch in value:
        if ch not in ALPHABET: raise ValueError('invalid TRON address')
        n=n*58+ALPHABET.index(ch)
    raw=n.to_bytes(25,'big')
    if raw[0]!=65 or raw[-4:]!=checksum(raw[:-4]) or not any(raw[1:21]):
        raise ValueError('invalid TRON address')
    return value

def from_raw(network,raw):
    return tron_encode(raw) if network=='tron' else '0x'+raw.hex()

def recover(network,message,signature):
    from eth_keys import keys
    from eth_utils import keccak
    raw=bytearray(hexbytes(signature,65))
    if raw[64] in (27,28): raw[64]-=27
    if raw[64] not in (0,1): raise ValueError('invalid signature')
    payload=message.encode('utf-8')
    prefix=b'\x19TRON Signed Message:\n' if network=='tron' else b'\x19Ethereum Signed Message:\n'
    try:
        pub=keys.Signature(bytes(raw)).recover_public_key_from_msg_hash(keccak(prefix+str(len(payload)).encode()+payload))
        return from_raw(network,pub.to_canonical_address())
    except Exception as exc:
        raise ValueError('invalid signature') from exc

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise Unavailable('provider_redirect')

def request(url,body,headers=None):
    if urlsplit(url).scheme!='https' or not urlsplit(url).hostname or urlsplit(url).username:
        raise Unavailable('provider_configuration')
    try:
        req=Request(url,json.dumps(body).encode(),{'Content-Type':'application/json','Accept':'application/json',**(headers or {})})
        with build_opener(NoRedirect()).open(req,timeout=8) as response:
            raw=response.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError('large response')
        data=json.loads(raw)
        if not isinstance(data,dict): raise ValueError('invalid response')
        return data
    except Exception as exc:
        raise Unavailable('provider_unavailable') from exc

def tron(path,body):
    key=os.environ.get('MASI_TRONGRID_API_KEY','').strip()
    return request('https://api.trongrid.io/walletsolidity/'+path,body,{'TRON-PRO-API-KEY':key} if key else {})

def bsc(method,params):
    url=os.environ.get('MASI_BSC_RPC_URL','').strip() or 'https://bsc-dataseed.bnbchain.org'
    res=request(url,{'jsonrpc':'2.0','id':1,'method':method,'params':params})
    if res.get('id')!=1 or 'error' in res or 'result' not in res:
        raise Unavailable('provider_unavailable')
    return res['result']

def quantity(x):
    if not isinstance(x,str) or not re.fullmatch(r'0x[0-9a-fA-F]+',x): raise ValueError('invalid quantity')
    return int(x,16)

def decimals(network,contract,destination):
    if network=='tron':
        res=tron('triggerconstantcontract',{'owner_address':destination,'contract_address':contract,'function_selector':'decimals()','visible':True})
        if res.get('result',{}).get('result') is not True: raise Unavailable('token_precision_unavailable')
        return int.from_bytes(hexbytes(res['constant_result'][0],32),'big')
    if quantity(bsc('eth_chainId',[]))!=56: raise Unavailable('wrong_chain')
    return int.from_bytes(hexbytes(bsc('eth_call',[{'to':contract,'data':'0x313ce567'},'finalized']),32),'big')

def log_entry(network,log,index):
    topics=log.get('topics',[])
    if not topics or hexbytes(topics[0],32).hex()!=TRANSFER: return None
    if len(topics)!=3: return None
    src,dst=hexbytes(topics[1],32),hexbytes(topics[2],32)
    if any(src[:12]) or any(dst[:12]): return None
    raw=log['address'].removeprefix('0x')
    if network=='tron' and len(raw)==42 and raw[:2]=='41': raw=raw[2:]
    return {'index':index,'contract':from_raw(network,hexbytes(raw,20)),'sender':from_raw(network,src[12:]),'destination':from_raw(network,dst[12:]),'units':str(int.from_bytes(hexbytes(log['data'],32),'big'))}

def inspect(network,txid):
    """Only trusted node results. No client-supplied receipt fields."""
    if network=='tron':
        info=tron('gettransactioninfobyid',{'value':txid})
        if not info or not info.get('id'): return {'state':'checking','reason':'not_final_or_not_found'}
        if info['id'].lower()!=txid: raise Unavailable('receipt_mismatch')
        if info.get('receipt',{}).get('result')!='SUCCESS' or info.get('result')=='FAILED': return {'state':'review','reason':'transaction_failed'}
        stamp=info['blockTimeStamp']//1000
        logs=[log_entry(network,l,i) for i,l in enumerate(info.get('log',[]))]
        return {'state':'final','stamp':stamp,'logs':[l for l in logs if l]}
    if network!='bsc': raise ValueError('invalid network')
    if quantity(bsc('eth_chainId',[]))!=56: raise Unavailable('wrong_chain')
    receipt=bsc('eth_getTransactionReceipt',['0x'+txid])
    if not receipt: return {'state':'checking','reason':'not_final_or_not_found'}
    if receipt['transactionHash'].lower()!='0x'+txid: raise Unavailable('receipt_mismatch')
    final=bsc('eth_getBlockByNumber',['finalized',False])
    height=quantity(receipt['blockNumber'])
    if height>quantity(final['number']): return {'state':'checking','reason':'not_final_or_not_found'}
    block=bsc('eth_getBlockByNumber',[receipt['blockNumber'],False])
    if not block or block['hash'].lower()!=receipt['blockHash'].lower() or '0x'+txid not in [x.lower() for x in block['transactions']]:
        return {'state':'checking','reason':'block_mismatch'}
    if quantity(receipt['status'])!=1: return {'state':'review','reason':'transaction_failed'}
    logs=[]
    for l in receipt.get('logs',[]):
        if l.get('removed') or l['transactionHash'].lower()!='0x'+txid or l['blockHash'].lower()!=block['hash'].lower(): raise Unavailable('receipt_mismatch')
        item=log_entry(network,l,quantity(l['logIndex']))
        if item: logs.append(item)
    return {'state':'final','stamp':quantity(block['timestamp']),'logs':logs,'block':height,'block_hash':block['hash'].lower()}
