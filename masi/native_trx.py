"""Read-only native TRX proof on TRON mainnet; deliberately not an order rail.

See https://developers.tron.network/docs/confirmation-semantics
and https://developers.tron.network/reference/gettransactioninfobyid-1.
"""
from dataclasses import dataclass
import re

from . import crypto_chain as chain

_ID = re.compile(r"[0-9a-f]{64}")
_CONTRACT = "TransferContract"
_CHECKING = {"state": "checking", "reason": "not_final_or_not_found"}
_MAX_SUN = 2**63 - 1


def tx_id(value):
    if not isinstance(value, str):
        raise ValueError("invalid_txid")
    normalized = value.lower().removeprefix("0x")
    if not _ID.fullmatch(normalized):
        raise ValueError("invalid_txid")
    return normalized


def _address(value):
    raw = chain.hexbytes(value, 21)
    if raw[0] != 0x41:
        raise ValueError("wrong_address_prefix")
    return chain.address("tron", chain.tron_encode(raw[1:]))


def inspect(txid):
    """Match both solidified records from the existing fixed TronGrid mainnet endpoint."""
    txid = tx_id(txid)
    body = {"value": txid, "visible": False}
    tx = chain.tron("gettransactionbyid", body)
    receipt = chain.tron("gettransactioninfobyid", body)
    if tx == {} or receipt == {}:
        return dict(_CHECKING)
    try:
        if tx_id(tx["txID"]) != txid or tx_id(receipt["id"]) != txid:
            raise chain.Unavailable("receipt_mismatch")
        contracts = tx["raw_data"]["contract"]
        results = tx["ret"]
        if not isinstance(contracts, list) or not isinstance(results, list):
            raise ValueError("invalid_contract")
        if len(contracts) != 1 or contracts[0]["type"] != _CONTRACT:
            return {"state": "review", "reason": "not_direct_native_transfer"}
        # Non-TVM TRX transfers omit the TVM status. Transaction.ret must
        # explicitly succeed; an omitted TransactionInfo result defaults to SUCESS.
        execution = receipt.get("receipt", {})
        if not isinstance(execution, dict) or len(results) != 1:
            raise ValueError("invalid_receipt")
        if (results[0]["contractRet"] != "SUCCESS" or
                receipt.get("result", "SUCESS") != "SUCESS" or
                execution.get("result", "SUCCESS") != "SUCCESS"):
            return {"state": "review", "reason": "transaction_failed"}
        height, stamp = receipt["blockNumber"], receipt["blockTimeStamp"]
        if type(height) is not int or height <= 0 or type(stamp) is not int or stamp <= 0:
            raise ValueError("invalid_block")
        param = contracts[0]["parameter"]
        if param["type_url"] != "type.googleapis.com/protocol.TransferContract":
            raise ValueError("invalid_contract")
        value = param["value"]
        amount = value["amount"]
        if type(amount) is not int or not 0 < amount <= _MAX_SUN:
            raise ValueError("invalid_amount")
        sender, destination = _address(value["owner_address"]), _address(value["to_address"])
        return dict(state="final", network="tron", asset="TRX", txid=txid,
                    stamp_ms=stamp, block=height, sender=sender, destination=destination, sun=amount)
    except (KeyError, IndexError, TypeError, ValueError, OverflowError) as exc:
        raise chain.Unavailable("invalid_native_trx_response") from exc


@dataclass(frozen=True)
class Quote:
    """Immutable eligibility input, not a payment authorization or reservation."""
    destination: str
    sun: int
    created_ms: int
    expires_ms: int

    def __post_init__(self):
        chain.address("tron", self.destination)
        if type(self.sun) is not int or not 0 < self.sun <= _MAX_SUN:
            raise ValueError("invalid_amount")
        if (type(self.created_ms) is not int or type(self.expires_ms) is not int
                or not 0 < self.created_ms < self.expires_ms):
            raise ValueError("invalid_invoice_window")


def eligible(quote, txid):
    """Exact match only. Caller still needs a unique address, replay ledger and atomic fulfillment."""
    result = inspect(txid)
    if result["state"] != "final":
        return False
    return (result["network"] == "tron" and result["asset"] == "TRX"
            and result["txid"] == tx_id(txid) and result["destination"] == quote.destination
            and result["sender"] != quote.destination and result["sun"] == quote.sun
            and quote.created_ms <= result["stamp_ms"] < quote.expires_ms)
