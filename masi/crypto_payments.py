"""USDT deposit verification for existing class orders; receive-only, no private keys."""
import base64
import hashlib
import json
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone

from . import orders, admin_events
from .scheduling import Conflict, TEHRAN

TRON = "tron"
BSC = "bsc"
NETWORKS = (TRON, BSC)
TRON_USDT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
# Binance's published BSC wallet integration token list; this is Binance-Peg,
# not a direct Tether-issued USDT contract. The distinction is shown to users.
BSC_USDT = "0x55d398326f99059fF775485246999027B3197955"
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
DDL = """
CREATE TABLE IF NOT EXISTS crypto_configs(
 network TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
 receive_address TEXT NOT NULL DEFAULT '', token_contract TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 0, updated INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS crypto_config_history(
 id INTEGER PRIMARY KEY AUTOINCREMENT, network TEXT NOT NULL, revision INTEGER NOT NULL,
 enabled INTEGER NOT NULL, receive_address TEXT NOT NULL, token_contract TEXT NOT NULL,
 changed_by TEXT NOT NULL, changed_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS crypto_order_intents(
 order_id TEXT NOT NULL, version INTEGER NOT NULL, network TEXT NOT NULL,
 destination TEXT NOT NULL, contract TEXT NOT NULL, decimals INTEGER NOT NULL,
 amount_units TEXT NOT NULL, amount_text TEXT NOT NULL, usd_total TEXT NOT NULL,
 conversion_policy TEXT NOT NULL, fee_policy TEXT NOT NULL, deadline INTEGER NOT NULL,
 config_revision INTEGER NOT NULL, status TEXT NOT NULL, created INTEGER NOT NULL,
 PRIMARY KEY(order_id,version));
CREATE INDEX IF NOT EXISTS crypto_intents_match ON crypto_order_intents(
 network,contract,destination,amount_units,status,deadline);
CREATE TABLE IF NOT EXISTS crypto_challenges(
 id TEXT PRIMARY KEY, order_id TEXT NOT NULL, version INTEGER NOT NULL,
 network TEXT NOT NULL, sender TEXT NOT NULL, message TEXT NOT NULL,
 expires INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS crypto_submissions(
 id TEXT PRIMARY KEY, order_id TEXT NOT NULL, network TEXT NOT NULL, txid TEXT NOT NULL,
 version INTEGER NOT NULL, sender TEXT NOT NULL DEFAULT '', signature_verified INTEGER NOT NULL DEFAULT 0,
 status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', event_index INTEGER,
 transfer_from TEXT NOT NULL DEFAULT '', transfer_to TEXT NOT NULL DEFAULT '',
 contract TEXT NOT NULL DEFAULT '', amount_units TEXT NOT NULL DEFAULT '',
 chain_stamp INTEGER, block_number TEXT NOT NULL DEFAULT '', evidence TEXT NOT NULL DEFAULT '{}',
 created INTEGER NOT NULL, updated INTEGER NOT NULL, due INTEGER NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, decision TEXT NOT NULL DEFAULT '',
 decision_by TEXT NOT NULL DEFAULT '', decision_at INTEGER, note TEXT NOT NULL DEFAULT '',
 UNIQUE(order_id,network,txid));
CREATE INDEX IF NOT EXISTS crypto_submissions_due ON crypto_submissions(status,due);
CREATE INDEX IF NOT EXISTS crypto_submissions_review ON crypto_submissions(status,created);
CREATE TABLE IF NOT EXISTS crypto_transfers(
 network TEXT NOT NULL, txid TEXT NOT NULL, event_index INTEGER NOT NULL,
 order_id TEXT NOT NULL, outcome TEXT NOT NULL, created INTEGER NOT NULL,
 PRIMARY KEY(network,txid,event_index));
"""

class ProviderUnavailable(RuntimeError):
    pass

def _now(s, now=None):
    return int(s._now(now))

def _ensure(s):
    with s.connect() as db:
        db.executescript(DDL)
        for network in NETWORKS:
            db.execute("INSERT OR IGNORE INTO crypto_configs(network) VALUES(?)", (network,))

def _b58decode(value):
    if not isinstance(value, str) or not value:
        raise ValueError("invalid address")
    number = 0
    for char in value:
        try:
            number = number * 58 + ALPHABET.index(char)
        except ValueError:
            raise ValueError("invalid address") from None
    raw = number.to_bytes((number.bit_length()+7)//8, "big") if number else b""
    return b"\0" * (len(value)-len(value.lstrip("1"))) + raw

def _b58encode(raw):
    number = int.from_bytes(raw, "big")
    encoded = ""
    while number:
        number, rem = divmod(number, 58)
        encoded = ALPHABET[rem] + encoded
    pad = len(raw)-len(raw.lstrip(b"\0"))
    return "1"*pad + (encoded or ("" if pad else "1"))

def tron_payload(address):
    raw = _b58decode(address)
    if len(raw) != 25 or hashlib.sha256(hashlib.sha256(raw[:-4]).digest()).digest()[:4] != raw[-4:]:
        raise ValueError("invalid TRON Base58Check address")
    if raw[0] != 0x41 or len(raw[:-4]) != 21:
        raise ValueError("TRON mainnet address required")
    return raw[:-4]

def tron_address(payload):
    if len(payload) != 21 or payload[0] != 0x41:
        raise ValueError("invalid TRON payload")
    checksum = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    return _b58encode(payload+checksum)

def _normal_address(network, value):
    if not isinstance(value, str) or len(value) > 100:
        raise ValueError("invalid address")
    value = value.strip()
    if network == TRON:
        return tron_address(tron_payload(value))
    if network == BSC and re.fullmatch(r"0x[0-9a-fA-F]{40}", value) and value.lower() != "0x"+"0"*40:
        return "0x"+value[2:].lower()
    raise ValueError("invalid network address")

def _contract(network, value):
    if not isinstance(value, str):
        raise ValueError("token contract required")
    expected = TRON_USDT if network == TRON else BSC_USDT
    if value.strip().lower() != expected.lower():
        raise ValueError("unsupported_usdt_contract")
    return expected

def _source(network):
    if network == TRON:
        return {
            "name": "TronGrid (TRON Mainnet)",
            "configured": bool(os.environ.get("MASI_TRONGRID_API_KEY", "").strip()),
            "reason": "ready" if os.environ.get("MASI_TRONGRID_API_KEY", "").strip() else "trongrid_api_key_missing",
            "endpoint": "https://api.trongrid.io",
        }
    url = os.environ.get("MASI_BSC_RPC_URL", "").strip()
    valid = False
    try:
        p = urllib.parse.urlsplit(url)
        valid = p.scheme == "https" and bool(p.hostname) or p.scheme == "http" and p.hostname in ("127.0.0.1","localhost","::1")
    except ValueError:
        pass
    return {
        "name": "BNB Smart Chain JSON-RPC",
        "configured": bool(url and valid),
        "reason": "ready" if url and valid else "bsc_rpc_url_missing_or_invalid",
        "endpoint": "configured" if url and valid else "not_configured",
    }

def config_status(s, *, include_history=False):
    _ensure(s)
    result = {}
    with s.connect() as db:
        rows = db.execute("SELECT * FROM crypto_configs ORDER BY network").fetchall()
        for row in rows:
            network = row["network"]
            src = _source(network)
            result[network] = {
                "enabled": bool(row["enabled"]), "receive_address": row["receive_address"],
                "token_contract": row["token_contract"], "revision": row["revision"],
                "updated": row["updated"], "source": src["name"],
                "source_status": src["reason"], "source_configured": src["configured"],
                "decimals": 6 if network == TRON else 18,
                "contract_expected": TRON_USDT if network == TRON else BSC_USDT,
                "label": "USDT · TRON (TRC20)" if network == TRON else "USDT · BNB Smart Chain (BEP20)",
                "issuer_note": "" if network == TRON else "Binance-Peg BSC token; Tether's supported-protocols page currently does not list native USDT on BNB Smart Chain.",
            }
        history = []
        if include_history:
            history = [dict(x) for x in db.execute(
                "SELECT network,revision,enabled,receive_address,token_contract,changed_by,changed_at FROM crypto_config_history ORDER BY id DESC LIMIT 50"
            )]
    return {"networks": result, "history": history}

def _http(url, *, method="GET", body=None, headers=None, timeout=12):
    data = None if body is None else json.dumps(body,separators=(",",":")).encode()
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as response:
            raw = response.read(1_500_000)
            if len(raw) >= 1_500_000:
                raise ProviderUnavailable("provider_response_too_large")
            return json.loads(raw.decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        if isinstance(exc, ProviderUnavailable):
            raise
        raise ProviderUnavailable("provider_unavailable") from None

def _tron_headers():
    key = os.environ.get("MASI_TRONGRID_API_KEY", "").strip()
    if not key:
        raise ProviderUnavailable("trongrid_api_key_missing")
    return {"TRON-PRO-API-KEY": key, "Accept": "application/json"}

def _tron_get(path, query=None):
    base = "https://api.trongrid.io"
    url = base+path
    if query:
        url += "?"+urllib.parse.urlencode(query)
    return _http(url, headers=_tron_headers())

def _tron_post(path, body):
    return _http("https://api.trongrid.io"+path, method="POST", body=body,
                 headers={**_tron_headers(),"Content-Type":"application/json"})

def _rpc(method, params):
    url = os.environ.get("MASI_BSC_RPC_URL", "").strip()
    src = _source(BSC)
    if not src["configured"]:
        raise ProviderUnavailable("bsc_rpc_url_missing_or_invalid")
    result = _http(url, method="POST", body={"jsonrpc":"2.0","id":1,"method":method,"params":params},
                   headers={"Content-Type":"application/json"})
    if not isinstance(result,dict) or result.get("error") or "result" not in result:
        raise ProviderUnavailable("bsc_rpc_error")
    return result["result"]

def _abi_string(raw):
    if not isinstance(raw,str) or not raw.startswith("0x"):
        return ""
    try:
        data=bytes.fromhex(raw[2:])
        if len(data)==32:
            return data.rstrip(b"\0").decode("ascii")
        offset=int.from_bytes(data[:32],"big")
        length=int.from_bytes(data[offset:offset+32],"big")
        return data[offset+32:offset+32+length].decode("utf-8")
    except Exception:
        return ""

def probe(network, receive_address, contract):
    if network == TRON:
        _normal_address(TRON, receive_address)
        if _contract(TRON, contract) != TRON_USDT:
            raise ValueError("unsupported_usdt_contract")
        response = _tron_get("/v1/contracts/"+TRON_USDT+"/events",
                             {"event_name":"Transfer","only_confirmed":"true","limit":1})
        if not isinstance(response,dict) or not isinstance(response.get("data"),list):
            raise ProviderUnavailable("trongrid_unexpected_response")
        return {"ok":True,"source":"TronGrid","decimals":6}
    _normal_address(BSC, receive_address)
    contract = _contract(BSC, contract)
    if _rpc("eth_chainId",[]) != "0x38":
        raise ProviderUnavailable("wrong_bsc_chain_id")
    code = _rpc("eth_getCode",[contract,"latest"])
    if not isinstance(code,str) or code in ("0x","0x0"):
        raise ValueError("token_contract_has_no_code")
    symbol = _abi_string(_rpc("eth_call",[{"to":contract,"data":"0x95d89b41"},"latest"]))
    decimals_raw = _rpc("eth_call",[{"to":contract,"data":"0x313ce567"},"latest"])
    try:
        decimals = int(decimals_raw,16)
    except (TypeError,ValueError):
        decimals = -1
    if symbol.upper() != "USDT" or decimals != 18:
        raise ValueError("token_metadata_mismatch")
    return {"ok":True,"source":"BSC JSON-RPC","decimals":18}

def configure(s, actor, values):
    _ensure(s)
    if not isinstance(values,dict) or set(values)!={"network","enabled","receive_address","token_contract"}:
        raise ValueError("invalid crypto settings")
    network=values["network"]
    if network not in NETWORKS or type(values["enabled"]) is not bool:
        raise ValueError("invalid crypto settings")
    address=values["receive_address"].strip() if isinstance(values["receive_address"],str) else ""
    contract=values["token_contract"].strip() if isinstance(values["token_contract"],str) else ""
    if values["enabled"]:
        address=_normal_address(network,address)
        contract=_contract(network,contract)
        probe(network,address,contract)
        from django.contrib.auth import get_user_model
        from .admin_mail import status as admin_mail_status
        owner=get_user_model().objects.filter(pk=actor,is_active=True,is_superuser=True,is_staff=True).first()
        if not owner:
            raise ValueError("owner_required")
        mail=admin_mail_status(s,owner)
        if not mail.get("recipient") or not mail.get("verified") or not mail.get("enabled",{}).get("payment"):
            raise ValueError("owner_payment_email_required")
    elif address or contract:
        if address:
            address=_normal_address(network,address)
        if contract:
            contract=_contract(network,contract)
    stamp=int(datetime.now(timezone.utc).timestamp())
    with s.write() as db:
        old=db.execute("SELECT * FROM crypto_configs WHERE network=?",(network,)).fetchone()
        revision=old["revision"]+1
        db.execute("""UPDATE crypto_configs SET enabled=?,receive_address=?,token_contract=?,
          revision=?,updated=? WHERE network=?""",
          (int(values["enabled"]),address,contract,revision,stamp,network))
        db.execute("""INSERT INTO crypto_config_history(network,revision,enabled,receive_address,
          token_contract,changed_by,changed_at) VALUES(?,?,?,?,?,?,?)""",
          (network,revision,int(values["enabled"]),address,contract,str(actor),stamp))
    return config_status(s,include_history=True)

def active_networks(s):
    status=config_status(s)["networks"]
    return {k:v for k,v in status.items() if v["enabled"] and v["source_configured"] and v["receive_address"] and v["token_contract"]}

def has_active_intent(s, pk):
    _ensure(s)
    with s.connect() as db:
        return bool(db.execute("SELECT 1 FROM crypto_order_intents WHERE order_id=? AND status='active' LIMIT 1",(pk,)).fetchone())

def _decimal_units(amount, decimals):
    if isinstance(amount,float) or not isinstance(amount,(str,int,Decimal)):
        raise TypeError("float amounts are forbidden")
    value=Decimal(amount)
    if not value.is_finite() or value<=0:
        raise ValueError("invalid amount")
    scaled=value*(Decimal(10)**decimals)
    if scaled!=scaled.to_integral_value():
        raise ValueError("amount_precision_exceeded")
    return int(scaled)

def _format_units(units, decimals):
    whole, fraction = divmod(int(units),10**decimals)
    if not fraction:
        return str(whole)
    tail=str(fraction).rjust(decimals,"0").rstrip("0")
    return str(whole)+"."+tail

def _qr(address):
    try:
        import qrcode
        from qrcode.image.svg import SvgPathImage
        qr=qrcode.QRCode(version=None,error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=6,border=4)
        qr.add_data(address)
        qr.make(fit=True)
        image=qr.make_image(image_factory=SvgPathImage)
        raw=image.to_string()
        if isinstance(raw,str):
            raw=raw.encode()
        return "data:image/svg+xml;base64,"+base64.b64encode(raw).decode("ascii")
    except Exception:
        return ""

def _intent_public(row):
    return {
        "version":row["version"],"network":row["network"],
        "network_label":"TRON · TRC20" if row["network"]==TRON else "BNB Smart Chain · BEP20",
        "destination":row["destination"],"contract":row["contract"],
        "decimals":row["decimals"],"amount_units":row["amount_units"],
        "amount":row["amount_text"],"currency":"USDT","usd_total":row["usd_total"],
        "conversion_policy":row["conversion_policy"],"fee_policy":row["fee_policy"],
        "deadline":row["deadline"],"config_revision":row["config_revision"],
        "qr_data_uri":_qr(row["destination"]),
        "warning":"Only send USDT on this exact network and token contract. Other assets or networks are not accepted.",
        "fee_note":"Network gas/transfer fees are paid separately by the sender and are not deducted from the exact USDT amount to receive.",
    }

def create_intent(s, student, pk, network):
    if network not in NETWORKS:
        raise ValueError("invalid network")
    _ensure(s)
    clock=_now(s)
    with s.write() as db:
        orders.expire(db,clock)
        order=orders.read(db,pk,student)
        if order["state"]!="held" or order["expires"]<=clock:
            raise Conflict("order_not_payable")
        if order["payment_state"]=="review":
            raise Conflict("payment_needs_manual_review")
        from . import paypal_sandbox
        if paypal_sandbox.mapped(s,pk):
            raise Conflict("payment_method_already_selected")
        cfg=db.execute("SELECT * FROM crypto_configs WHERE network=?",(network,)).fetchone()
        src=_source(network)
        if not cfg or not cfg["enabled"] or not src["configured"] or not cfg["receive_address"] or not cfg["token_contract"]:
            raise Conflict("crypto_network_unavailable")
        current=db.execute("SELECT * FROM crypto_order_intents WHERE order_id=? AND status='active' ORDER BY version DESC LIMIT 1",(pk,)).fetchone()
        if current:
            pending=db.execute("SELECT 1 FROM crypto_submissions WHERE order_id=? AND status IN ('checking','review') LIMIT 1",(pk,)).fetchone()
            if pending:
                raise Conflict("payment_already_submitted")
            if current["network"]==network:
                return _intent_public(current)
            db.execute("UPDATE crypto_order_intents SET status='superseded' WHERE order_id=? AND status='active'",(pk,))
            db.execute("UPDATE crypto_challenges SET used=1 WHERE order_id=? AND version=?",(pk,current["version"]))
        version=db.execute("SELECT COALESCE(MAX(version),0)+1 FROM crypto_order_intents WHERE order_id=?",(pk,)).fetchone()[0]
        decimals=6 if network==TRON else 18
        units=_decimal_units(order["total"],decimals)
        amount=_format_units(units,decimals)
        db.execute("""INSERT INTO crypto_order_intents VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
          (pk,version,network,cfg["receive_address"],cfg["token_contract"],decimals,str(units),amount,
           order["total"],"1 USD = 1 USDT; no spread; exact amount",
           "Sender pays network fee separately; invoice amount is not reduced",
           order["expires"],cfg["revision"],"active",clock))
        row=db.execute("SELECT * FROM crypto_order_intents WHERE order_id=? AND version=?",(pk,version)).fetchone()
        return _intent_public(row)

def _normal_sender(network, value):
    return _normal_address(network,value)

def _message(order, intent, sender, nonce, expires):
    label="TRON TRC20" if intent["network"]==TRON else "BNB Smart Chain BEP20"
    return "\n".join((
        "Masi English payment ownership proof",
        "Domain: masienglish.ir",
        "Order: "+order["id"],
        "Network: "+label,
        "Token contract: "+intent["contract"],
        "Receive address: "+intent["destination"],
        "Amount: "+intent["amount_text"]+" USDT",
        "Sender address: "+sender,
        "Order deadline (UTC): "+datetime.fromtimestamp(intent["deadline"],timezone.utc).isoformat(),
        "Challenge expires (UTC): "+datetime.fromtimestamp(expires,timezone.utc).isoformat(),
        "Nonce: "+nonce,
        "This message authorizes no token transfer and no spending allowance.",
    ))

def issue_challenge(s, student, pk, sender):
    _ensure(s)
    clock=_now(s)
    with s.write() as db:
        orders.expire(db,clock)
        order=orders.read(db,pk,student)
        if order["state"]!="held" or order["expires"]<=clock:
            raise Conflict("order_not_payable")
        intent=db.execute("SELECT * FROM crypto_order_intents WHERE order_id=? AND status='active' ORDER BY version DESC LIMIT 1",(pk,)).fetchone()
        if not intent:
            raise Conflict("crypto_intent_required")
        sender=_normal_sender(intent["network"],sender)
        expires=min(order["expires"],clock+600)
        nonce=secrets.token_urlsafe(24)
        message=_message(order,intent,sender,nonce,expires)
        challenge=secrets.token_urlsafe(24)
        db.execute("INSERT INTO crypto_challenges VALUES(?,?,?,?,?,?,?,?,?)",
                   (challenge,pk,intent["version"],intent["network"],sender,message,expires,0,clock))
        return {"challenge_id":challenge,"message":message,"expires":expires,"network":intent["network"],"sender":sender}

def _recover_sender(network, message, signature):
    try:
        from eth_hash.auto import keccak
        from eth_keys import keys
        raw=bytes.fromhex(signature[2:] if signature.startswith("0x") else signature)
        if len(raw)!=65:
            return None
        r=int.from_bytes(raw[:32],"big")
        ss=int.from_bytes(raw[32:64],"big")
        v=raw[64]
        if v in (27,28):
            v-=27
        if v not in (0,1):
            return None
        prefix=b"\x19TRON Signed Message:\n" if network==TRON else b"\x19Ethereum Signed Message:\n"
        payload=message.encode("utf-8")
        digest=keccak(prefix+str(len(payload)).encode("ascii")+payload)
        public=keys.Signature(vrs=(v,r,ss)).recover_public_key_from_msg_hash(digest)
        address=keccak(public.to_bytes())[-20:]
        if network==TRON:
            return tron_address(b"\x41"+address)
        return "0x"+address.hex()
    except Exception:
        return None

def _normal_txid(network, txid):
    if network==TRON and isinstance(txid,str) and re.fullmatch(r"[0-9a-fA-F]{64}",txid):
        return txid.lower()
    if network==BSC and isinstance(txid,str) and re.fullmatch(r"0x[0-9a-fA-F]{64}",txid):
        return txid.lower()
    raise ValueError("invalid_transaction_id")

def submit(s, student, pk, network, txid, *, sender="", signature="", challenge_id=""):
    if network not in NETWORKS:
        raise ValueError("invalid network")
    txid=_normal_txid(network,txid)
    _ensure(s)
    clock=_now(s)
    with s.write() as db:
        order=orders.read(db,pk,student)
        intent=db.execute("SELECT * FROM crypto_order_intents WHERE order_id=? AND network=? ORDER BY version DESC LIMIT 1",(pk,network)).fetchone()
        if not intent:
            intent=db.execute("SELECT * FROM crypto_order_intents WHERE order_id=? ORDER BY version DESC LIMIT 1",(pk,)).fetchone()
        if not intent:
            raise Conflict("crypto_intent_required")
        existing=db.execute("SELECT * FROM crypto_submissions WHERE order_id=? AND network=? AND txid=?",(pk,network,txid)).fetchone()
        if existing:
            return dict(existing)
        sender_value=""
        verified=False
        if challenge_id and signature and sender:
            challenge=db.execute("SELECT * FROM crypto_challenges WHERE id=? AND order_id=?",(challenge_id,pk)).fetchone()
            if challenge and not challenge["used"] and challenge["expires"]>clock and challenge["network"]==network and challenge["version"]==intent["version"]:
                try:
                    sender_value=_normal_sender(network,sender)
                except ValueError:
                    sender_value=""
                db.execute("UPDATE crypto_challenges SET used=1 WHERE id=? AND used=0",(challenge_id,))
                recovered=_recover_sender(network,challenge["message"],signature)
                verified=bool(sender_value and sender_value==challenge["sender"] and recovered and recovered.lower()==sender_value.lower())
        submission=secrets.token_urlsafe(24)
        db.execute("""INSERT INTO crypto_submissions(id,order_id,network,txid,version,sender,
          signature_verified,status,reason,created,updated,due) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
          (submission,pk,network,txid,intent["version"],sender_value,int(verified),
           "checking","awaiting_chain_confirmation",clock,clock,clock))
        return dict(db.execute("SELECT * FROM crypto_submissions WHERE id=?",(submission,)).fetchone())

def _decode_topic(value):
    if not isinstance(value,str):
        return ""
    v=value[2:] if value.startswith("0x") else value
    return v[-40:].lower() if len(v)>=40 else ""

def _parse_logs(logs, network, txid, stamp, block):
    found=[]
    for index,log in enumerate(logs or []):
        topics=log.get("topics") or []
        topic0=str(topics[0]).lower() if topics else ""
        if topic0 and not topic0.startswith("0x"): topic0="0x"+topic0
        if len(topics)<3 or topic0!=TRANSFER_TOPIC:
            continue
        data=log.get("data","")
        try:
            units=int(data,16)
        except (TypeError,ValueError):
            continue
        address=str(log.get("address",""))
        if network==TRON:
            contract="0x"+address.lower().removeprefix("0x")[-40:]
            event_index=int(log.get("event_index",index))
            sender="0x"+_decode_topic(topics[1])
            recipient="0x"+_decode_topic(topics[2])
        else:
            contract="0x"+address.lower().removeprefix("0x")
            event_index=int(log.get("logIndex","0x"+format(index,"x")),16) if isinstance(log.get("logIndex","0x"+format(index,"x")),str) else int(log["logIndex"])
            sender="0x"+_decode_topic(topics[1])
            recipient="0x"+_decode_topic(topics[2])
        found.append({"network":network,"txid":txid,"event_index":event_index,
                      "contract":contract,"from":sender,"to":recipient,
                      "amount_units":str(units),"stamp":stamp,"block":str(block)})
    return found

def _tron_address_hex(value):
    payload=tron_payload(value)
    return payload[-20:].hex()

def _tron_evidence(txid):
    tx=_tron_post("/walletsolidity/gettransactionbyid",{"value":txid})
    if not isinstance(tx,dict) or not tx.get("txID"):
        return {"state":"checking","reason":"not_solidified"}
    info=_tron_post("/walletsolidity/gettransactioninfobyid",{"value":txid})
    if not isinstance(info,dict) or not info.get("id"):
        return {"state":"checking","reason":"solidified_receipt_pending"}
    receipt=info.get("receipt") or {}
    if receipt.get("result")!="SUCCESS":
        return {"state":"failed","reason":"chain_execution_failed","events":[]}
    stamp=int(info.get("blockTimeStamp",0))//1000
    block=info.get("blockNumber",0)
    return {"state":"final","events":_parse_logs(info.get("log",[]),TRON,txid,stamp,block),
            "stamp":stamp,"block":str(block),"success":True}

def _bsc_evidence(txid):
    receipt=_rpc("eth_getTransactionReceipt",[txid])
    tx=_rpc("eth_getTransactionByHash",[txid])
    if receipt is None or tx is None:
        return {"state":"checking","reason":"transaction_not_indexed"}
    if receipt.get("transactionHash","").lower()!=txid or tx.get("hash","").lower()!=txid:
        return {"state":"review","reason":"transaction_hash_mismatch","events":[]}
    if receipt.get("status")!="0x1":
        return {"state":"failed","reason":"chain_execution_failed","events":[]}
    block_number=int(receipt["blockNumber"],16)
    final=_rpc("eth_getBlockByNumber",["finalized",False])
    if not isinstance(final,dict) or not final.get("number"):
        return {"state":"checking","reason":"finalized_block_unavailable"}
    if block_number>int(final["number"],16):
        return {"state":"checking","reason":"awaiting_finality"}
    block=_rpc("eth_getBlockByNumber",[receipt["blockNumber"],False])
    stamp=int(block["timestamp"],16)
    return {"state":"final","events":_parse_logs(receipt.get("logs",[]),BSC,txid,stamp,block_number),
            "stamp":stamp,"block":str(block_number),"success":True}

def _evidence(network, txid):
    if network==TRON:
        return _tron_evidence(txid)
    return _bsc_evidence(txid)

def _address_bytes(network, value):
    if network==TRON:
        if isinstance(value,str) and value.startswith("T"):
            return tron_payload(value)[-20:]
        if isinstance(value,str):
            raw=value[2:] if value.startswith("0x") else value
            if len(raw)==42 and raw[:2].lower()=="41": raw=raw[2:]
            if len(raw)==40: return bytes.fromhex(raw)
        raise ValueError("invalid TRON address")
    if isinstance(value,str) and re.fullmatch(r"0x[0-9a-fA-F]{40}",value):
        return bytes.fromhex(value[2:])
    raise ValueError("invalid EVM address")

def _same_address(network, left, right):
    try:
        return _address_bytes(network,left)==_address_bytes(network,right)
    except (ValueError,TypeError):
        return False

def _event_matches(event, intent):
    return (_same_address(intent["network"],event["contract"],intent["contract"])
            and _same_address(intent["network"],event["to"],intent["destination"]))

def _public_submission(row):
    if not row:
        return None
    return {k:row[k] for k in ("id","order_id","network","txid","status","reason","event_index",
       "transfer_from","transfer_to","contract","amount_units","chain_stamp","block_number",
       "created","updated","decision","note")}

def _mark(s, submission_id, status, reason, *, event=None, due=None):
    clock=int(datetime.now(timezone.utc).timestamp())
    with s.write() as db:
        row=db.execute("SELECT * FROM crypto_submissions WHERE id=?",(submission_id,)).fetchone()
        if not row:
            return None
        if row["status"]!="checking":
            return dict(row)
        values=event or {}
        db.execute("""UPDATE crypto_submissions SET status=?,reason=?,event_index=?,transfer_from=?,
          transfer_to=?,contract=?,amount_units=?,chain_stamp=?,block_number=?,evidence=?,
          updated=?,due=?,attempts=attempts+CASE WHEN ?='checking' THEN 1 ELSE 0 END WHERE id=?""",
          (status,reason,values.get("event_index"),values.get("from",""),values.get("to",""),
           values.get("contract",""),values.get("amount_units",""),values.get("stamp"),
           str(values.get("block","")),json.dumps(values,separators=(",",":")),clock,
           due if due is not None else clock,status,submission_id))
        return dict(db.execute("SELECT * FROM crypto_submissions WHERE id=?",(submission_id,)).fetchone())

def _confirm(db, order, intent, event, *, manual=False, actor=""):
    pk=order["id"]
    clock=int(datetime.now(timezone.utc).timestamp())
    if order["state"] not in ("held","expired"):
        raise Conflict("order_not_confirmable")
    if any(int(l["start"])<=clock for l in order["lessons"]):
        raise Conflict("lesson_started")
    if order["state"]=="expired":
        for lesson in order["lessons"]:
            start=int(lesson["start"]); duration=int(lesson["duration"])
            if db.execute("""SELECT 1 FROM bookings WHERE cancelled=0 AND start<? AND start+duration*60>? LIMIT 1""",
                          (start+duration*60,start)).fetchone():
                raise Conflict("slots_unavailable")
            if orders.occupied(db,start,duration,clock,ignore_order=pk):
                raise Conflict("slots_unavailable")
            for cell in range(start,start+duration*60,1800):
                if not db.execute("SELECT 1 FROM availability WHERE start=?",(cell,)).fetchone():
                    raise Conflict("slots_unavailable")
        db.execute("UPDATE class_orders SET state='held' WHERE id=?",(pk,))
    elif order["state"]!="held":
        raise Conflict("order_not_confirmable")
    owner=db.execute("SELECT student FROM class_orders WHERE id=?",(pk,)).fetchone()["student"]
    db.execute("UPDATE class_orders SET state='confirmed',payment_state='paid' WHERE id=?",(pk,))
    booking_ids=[]
    for lesson in order["lessons"]:
        bid=db.execute("INSERT INTO bookings(student,start,duration) VALUES(?,?,?)",
                       (owner,lesson["start"],lesson["duration"])).lastrowid
        orders.snapshot(db,bid,lesson)
        from .extras import save_context
        save_context(db,bid,order["zone"],order["language"])
        admin_events.booking(db,bid,owner,lesson["start"],lesson["duration"],order["zone"])
        db.execute("UPDATE order_lessons SET booking_id=? WHERE order_id=? AND position=?",
                   (bid,pk,lesson["position"]))
        booking_ids.append(bid)
    reference=event["txid"]+":"+str(event["event_index"])
    provider="crypto-"+intent["network"]
    db.execute("INSERT INTO payment_attempts VALUES(?,?,?,?)",(provider,reference,pk,"paid"))
    db.execute("INSERT INTO payment_events VALUES(?,?,?,?)",(provider,reference,pk,"paid"))
    admin_events.payment(db,pk,provider,reference,_format_units(event["amount_units"],intent["decimals"]),"USDT")
    receipt_payload={
        "student":owner,"order":pk,"amount":_format_units(event["amount_units"],intent["decimals"]),
        "currency":"USDT","network":intent["network"],"txid":event["txid"],
        "bookings":[{"id":bid,"start":int(lesson["start"]),"duration":int(lesson["duration"])}
                    for bid,lesson in zip(booking_ids,order["lessons"])],
        "lang":order["language"],"zone":order["zone"],
    }
    admin_events.student_receipt(db,pk,receipt_payload)
    db.execute("INSERT INTO crypto_transfers VALUES(?,?,?,?,?,?)",
               (intent["network"],event["txid"],event["event_index"],pk,"manual_paid" if manual else "paid",clock))
    return booking_ids

def _candidate_count(db, intent, event, clock):
    rows=db.execute("""SELECT i.order_id,o.state,o.expires FROM crypto_order_intents i
      JOIN class_orders o ON o.id=i.order_id
      WHERE i.network=? AND lower(i.contract)=lower(?) AND i.destination=? AND i.amount_units=?
        AND i.status='active' AND o.state='held' AND o.expires>? AND o.payment_state='pending'
        AND o.created<=? AND i.deadline>=?""",
      (intent["network"],intent["contract"],intent["destination"],intent["amount_units"],clock,
       event["stamp"],event["stamp"])).fetchall()
    return [r["order_id"] for r in rows]

def _evaluate(s, submission_id, evidence):
    clock=int(datetime.now(timezone.utc).timestamp())
    with s.write() as db:
        sub=db.execute("SELECT * FROM crypto_submissions WHERE id=?",(submission_id,)).fetchone()
        if not sub:
            return None
        if sub["status"]!="checking":
            return dict(sub)
        order=orders.read(db,sub["order_id"])
        intent=db.execute("SELECT * FROM crypto_order_intents WHERE order_id=? AND version=?",
                          (sub["order_id"],sub["version"])).fetchone()
        if not intent:
            return _update_in_tx(db,sub,"review","intent_snapshot_missing")
        if evidence["state"]=="checking":
            return _update_in_tx(db,sub,"checking",evidence.get("reason","awaiting_chain_confirmation"),due=clock+30)
        if evidence["state"]=="failed":
            return _update_in_tx(db,sub,"failed",evidence.get("reason","chain_execution_failed"))
        if evidence["state"]!="final":
            return _update_in_tx(db,sub,"review",evidence.get("reason","chain_evidence_unavailable"))
        events=evidence.get("events",[])
        if sub["network"]!=intent["network"]:
            return _update_in_tx(db,sub,"review","wrong_network",evidence=evidence)
        same_destination=[e for e in events if _same_address(sub["network"],e["to"],intent["destination"])]
        matching=[e for e in same_destination if _event_matches(e,intent)]
        if len(matching)!=1:
            reason="wrong_token_or_contract" if same_destination else "no_transfer_to_receive_address"
            if len(matching)>1: reason="ambiguous_transfer_events"
            return _update_in_tx(db,sub,"review",reason,evidence=evidence,
                                 event=matching[0] if matching else (same_destination[0] if same_destination else None))
        event=dict(matching[0])
        event.update(txid=sub["txid"],stamp=evidence["stamp"],block=evidence["block"])
        if str(event["amount_units"])!=str(intent["amount_units"]):
            reason="amount_too_low" if int(event["amount_units"])<int(intent["amount_units"]) else "amount_too_high"
            return _update_in_tx(db,sub,"review",reason,evidence=evidence,event=event)
        if event["stamp"]<order["created"]:
            return _update_in_tx(db,sub,"review","transfer_before_order",evidence=evidence,event=event)
        if event["stamp"]>intent["deadline"] or clock>intent["deadline"]:
            return _update_in_tx(db,sub,"review","late_payment",evidence=evidence,event=event)
        if intent["status"]!="active":
            return _update_in_tx(db,sub,"review","network_or_address_changed",evidence=evidence,event=event)
        if not sub["signature_verified"] or not sub["sender"]:
            return _update_in_tx(db,sub,"review","sender_signature_required",evidence=evidence,event=event)
        if not _same_address(sub["network"],sub["sender"],event["from"]):
            return _update_in_tx(db,sub,"review","signature_sender_mismatch",evidence=evidence,event=event)
        if order["state"]!="held" or order["payment_state"]!="pending":
            return _update_in_tx(db,sub,"review","order_hold_expired_or_changed",evidence=evidence,event=event)
        candidates=_candidate_count(db,intent,event,clock)
        if candidates!=[order["id"]]:
            return _update_in_tx(db,sub,"review","ambiguous_open_order_match",evidence=evidence,event=event)
        used=db.execute("SELECT order_id FROM crypto_transfers WHERE network=? AND txid=? AND event_index=?",
                        (sub["network"],sub["txid"],event["event_index"])).fetchone()
        if used:
            return _update_in_tx(db,sub,"review","transfer_already_used",evidence=evidence,event=event)
        try:
            _confirm(db,order,intent,event)
        except Conflict as exc:
            return _update_in_tx(db,sub,"review",str(exc),evidence=evidence,event=event)
        return _update_in_tx(db,sub,"paid","confirmed",evidence=evidence,event=event)

def _update_in_tx(db, sub, status, reason, *, evidence=None, event=None, due=None):
    clock=int(datetime.now(timezone.utc).timestamp())
    event=event or {}
    db.execute("""UPDATE crypto_submissions SET status=?,reason=?,event_index=?,transfer_from=?,
      transfer_to=?,contract=?,amount_units=?,chain_stamp=?,block_number=?,evidence=?,
      updated=?,due=?,attempts=attempts+CASE WHEN ?='checking' THEN 1 ELSE 0 END WHERE id=? AND status='checking'""",
      (status,reason,event.get("event_index"),event.get("from",""),event.get("to",""),
       event.get("contract",""),event.get("amount_units",""),event.get("stamp"),
       str(event.get("block","")),json.dumps(evidence or {},separators=(",",":")),
       clock,due if due is not None else clock,status,sub["id"]))
    return dict(db.execute("SELECT * FROM crypto_submissions WHERE id=?",(sub["id"],)).fetchone())

def process_submission(s, submission_id):
    _ensure(s)
    with s.connect() as db:
        row=db.execute("SELECT * FROM crypto_submissions WHERE id=?",(submission_id,)).fetchone()
    if not row or row["status"] not in ("checking",):
        return _public_submission(row) if row else None
    with s.connect() as db:
        order=db.execute("SELECT expires FROM class_orders WHERE id=?",(row["order_id"],)).fetchone()
    clock=_now(s)
    if order and row["attempts"]>=20 and clock>order["expires"]+900:
        return _public_submission(_mark(s,submission_id,"review","transaction_not_found_or_wrong_network"))
    try:
        evidence=_evidence(row["network"],row["txid"])
    except ProviderUnavailable:
        clock=int(datetime.now(timezone.utc).timestamp())
        return _mark(s,submission_id,"checking","rpc_unavailable",due=clock+60)
    return _public_submission(_evaluate(s,submission_id,evidence))

def run(s, limit=30):
    _ensure(s)
    clock=_now(s)
    with s.connect() as db:
        ids=[r["id"] for r in db.execute(
            "SELECT id FROM crypto_submissions WHERE status='checking' AND due<=? ORDER BY due,created LIMIT ?",
            (clock,limit)).fetchall()]
    result={}
    for submission_id in ids:
        try:
            row=process_submission(s,submission_id)
            state=row["status"] if row else "missing"
        except Exception:
            state="checking"
            _mark(s,submission_id,"checking","verification_temporarily_unavailable",due=clock+60)
        result[state]=result.get(state,0)+1
    return result

def order_state(s, student, pk):
    _ensure(s)
    order=orders.get(s,student,pk)
    with s.connect() as db:
        intent=db.execute("SELECT * FROM crypto_order_intents WHERE order_id=? AND status='active' ORDER BY version DESC LIMIT 1",(pk,)).fetchone()
        submissions=[_public_submission(dict(x)) for x in db.execute(
            "SELECT * FROM crypto_submissions WHERE order_id=? ORDER BY created DESC LIMIT 10",(pk,)).fetchall()]
    return {"order":order,"crypto_intent":_intent_public(intent) if intent else None,
            "crypto_submissions":submissions}

def review_queue(s):
    _ensure(s)
    with s.connect() as db:
        rows=db.execute("""SELECT c.*,o.total,o.currency,o.state AS order_state,o.expires,
          i.destination,i.contract AS expected_contract,i.amount_text AS expected_amount,
          i.amount_units AS expected_units,i.deadline AS payment_deadline
          FROM crypto_submissions c JOIN class_orders o ON o.id=c.order_id
          LEFT JOIN crypto_order_intents i ON i.order_id=c.order_id AND i.version=c.version
          WHERE c.status='review' ORDER BY c.created LIMIT 200""").fetchall()
    return [dict(x) for x in rows]

def review_decision(s, submission_id, actor, decision, note=""):
    if decision not in ("approve","reject") or not isinstance(note,str) or len(note)>500:
        raise ValueError("invalid review decision")
    _ensure(s)
    clock=_now(s)
    with s.write() as db:
        sub=db.execute("SELECT * FROM crypto_submissions WHERE id=?",(submission_id,)).fetchone()
        if not sub or sub["status"]!="review":
            raise Conflict("review_item_unavailable")
        evidence=json.loads(sub["evidence"] or "{}")
        event=None
        if isinstance(evidence,dict) and evidence.get("events"):
            matching=[e for e in evidence["events"] if e.get("event_index")==sub["event_index"]]
            if matching:
                event=dict(matching[0])
        if decision=="reject":
            if sub["event_index"] is not None:
                db.execute("INSERT OR IGNORE INTO crypto_transfers VALUES(?,?,?,?,?,?)",
                           (sub["network"],sub["txid"],sub["event_index"],sub["order_id"],"rejected",clock))
            db.execute("""UPDATE crypto_submissions SET status='rejected',decision='reject',
              decision_by=?,decision_at=?,note=?,updated=? WHERE id=?""",
              (str(actor),clock,note,clock,submission_id))
            return {"status":"rejected"}
        intent=db.execute("SELECT * FROM crypto_order_intents WHERE order_id=? AND version=?",
                          (sub["order_id"],sub["version"])).fetchone()
        if not intent or not event or not evidence.get("state")=="final":
            raise Conflict("verified_transfer_required")
        event.update(txid=sub["txid"],stamp=evidence.get("stamp"),block=evidence.get("block"))
        if sub["network"]!=intent["network"] or not _event_matches(event,intent):
            raise Conflict("wrong_network_or_token")
        if str(event["amount_units"])!=str(intent["amount_units"]):
            raise Conflict("amount_mismatch")
        if event.get("stamp") is None or event["stamp"]<0:
            raise Conflict("invalid_chain_timestamp")
        used=db.execute("SELECT order_id FROM crypto_transfers WHERE network=? AND txid=? AND event_index=?",
                        (sub["network"],sub["txid"],sub["event_index"])).fetchone()
        if used:
            raise Conflict("transfer_already_used")
        orders.expire(db,clock)
        order=orders.read(db,sub["order_id"])
        if order["state"] not in ("held","expired"):
            raise Conflict("order_not_confirmable")
        _confirm(db,order,intent,event,manual=True,actor=str(actor))
        db.execute("""UPDATE crypto_submissions SET status='paid',reason='owner_approved',
          decision='approve',decision_by=?,decision_at=?,note=?,updated=? WHERE id=?""",
          (str(actor),clock,note,clock,submission_id))
        return {"status":"paid","order":sub["order_id"]}

def _mark(s, submission_id, status, reason, *, event=None, due=None):
    clock=int(datetime.now(timezone.utc).timestamp())
    with s.write() as db:
        row=db.execute("SELECT * FROM crypto_submissions WHERE id=?",(submission_id,)).fetchone()
        if not row:
            return None
        if row["status"]!="checking":
            return dict(row)
        values=event or {}
        db.execute("""UPDATE crypto_submissions SET status=?,reason=?,event_index=?,transfer_from=?,
          transfer_to=?,contract=?,amount_units=?,chain_stamp=?,block_number=?,evidence=?,
          updated=?,due=?,attempts=attempts+CASE WHEN ?='checking' THEN 1 ELSE 0 END
          WHERE id=? AND status='checking'""",
          (status,reason,values.get("event_index"),values.get("from",""),values.get("to",""),
           values.get("contract",""),values.get("amount_units",""),values.get("stamp"),
           str(values.get("block","")),json.dumps(values,separators=(",",":")),clock,
           due if due is not None else clock,status,submission_id))
        return dict(db.execute("SELECT * FROM crypto_submissions WHERE id=?",(submission_id,)).fetchone())
