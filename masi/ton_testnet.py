"""Testnet-only settings and evidence validation. No RPC, wallet connection,
QR, checkout registration or booking settlement is enabled by this module.
A normalized receipt is a fixture until a trusted on-chain adapter exists.
"""
import os
import re
from dataclasses import dataclass

CHAIN="-3"
ADDRESS=re.compile(r"(?:0|-1):[0-9a-fA-F]{64}\Z")
HASH=re.compile(r"[0-9a-fA-F]{64}\Z")

def raw_address(value):
    if not isinstance(value,str) or not ADDRESS.fullmatch(value):
        raise ValueError("canonical raw TON address required")
    return value.lower()

@dataclass(frozen=True)
class Config:
    chain:str
    kind:str
    asset:str
    destination:str
    decimals:int
    master:str|None=None

def config(values=None):
    v=os.environ if values is None else values
    if v.get("MASI_TON_TESTNET_ENABLED")!="1":
        return None
    if v.get("MASI_TON_NETWORK")!=CHAIN:
        raise ValueError("Only TON Testnet (-3) is permitted")
    kind=v.get("MASI_TON_ASSET_KIND")
    asset=v.get("MASI_TON_ASSET_CODE","")
    if kind not in ("native","jetton") or not re.fullmatch(r"[A-Z0-9_-]{1,24}",asset):
        raise ValueError("explicit testnet asset kind and code required")
    decimals=int(v.get("MASI_TON_ASSET_DECIMALS","-1"))
    if not 0<=decimals<=18 or (kind=="native" and decimals!=9):
        raise ValueError("invalid testnet asset precision")
    master=raw_address(v.get("MASI_TON_JETTON_MASTER")) if kind=="jetton" else None
    if kind=="native" and v.get("MASI_TON_JETTON_MASTER"):
        raise ValueError("native asset must not have a jetton master")
    return Config(CHAIN,kind,asset,raw_address(v.get("MASI_TON_DESTINATION")),decimals,master)

def check_fixture(cfg,invoice,receipt):
    """Pure evidence contract only, not a proof of blockchain authenticity.
    Units are exact integers. A future adapter must derive all receipt fields
    from verified testnet chain data, never from browser submissions.
    """
    if cfg is None or cfg.chain!=CHAIN:
        raise ValueError("testnet config required")
    amount=invoice.get("units")
    if type(amount) is not int or amount<=0:
        raise ValueError("positive atomic units required")
    if (receipt.get("chain")!=CHAIN or receipt.get("kind")!=cfg.kind
        or receipt.get("master")!=cfg.master or receipt.get("destination")!=cfg.destination
        or receipt.get("invoice")!=invoice.get("id") or not invoice.get("id")
        or receipt.get("final") is not True or receipt.get("success") is not True
        or not isinstance(receipt.get("tx_hash"),str) or not HASH.fullmatch(receipt["tx_hash"])):
        return "review"
    if type(receipt.get("units")) is not int or receipt["units"]!=amount:
        return "review"
    if type(receipt.get("stamp")) is not int or type(invoice.get("expires")) is not int or type(invoice.get("created")) is not int:
        return "review"
    if not invoice["created"]<=receipt["stamp"]<invoice["expires"]:
        return "review"
    return "fixture_match"
