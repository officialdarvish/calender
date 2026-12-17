import copy
import unittest
from unittest.mock import patch
from masi import crypto_chain as chain, native_trx as trx


class NativeTrxTests(unittest.TestCase):
    def setUp(self):
        self.txid = "ab" * 32
        self.sender = "01" * 20
        self.dest = "02" * 20
        self.value = dict(owner_address="41" + self.sender, to_address="41" + self.dest, amount=1234567)
        self.tx = dict(txID=self.txid, ret=[{"contractRet": "SUCCESS"}], raw_data={"contract": [
            {"type": "TransferContract", "parameter": {"type_url": "type.googleapis.com/protocol.TransferContract",
                                                        "value": self.value}}]})
        self.receipt = dict(id=self.txid, blockNumber=100, blockTimeStamp=10001, receipt={"net_fee": 100})
        self.api = patch.object(chain, "tron", side_effect=lambda path, body: {
            "gettransactionbyid": self.tx, "gettransactioninfobyid": self.receipt}[path]).start()
        self.addCleanup(patch.stopall)
        self.quote = trx.Quote(chain.tron_encode(bytes.fromhex(self.dest)), 1234567, 10000, 11000)

    def test_exact_native_and_both_lookup_endpoints(self):
        self.assertTrue(trx.eligible(self.quote, "0x" + self.txid.upper()))
        self.assertEqual([(c.args[0], c.args[1]) for c in self.api.call_args_list], [
            ("gettransactionbyid", {"value": self.txid, "visible": False}),
            ("gettransactioninfobyid", {"value": self.txid, "visible": False})])

    def test_amount_destination_time_and_self_transfer(self):
        for changed in [
            dict(amount=1234566), dict(amount=1234568), dict(to_address="41"+"03"*20),
            dict(owner_address="41"+self.dest),
        ]:
            with patch.dict(self.value, changed):
                self.assertFalse(trx.eligible(self.quote, self.txid))
        for stamp in (9999, 11000):
            with patch.dict(self.receipt, {"blockTimeStamp": stamp}):
                self.assertFalse(trx.eligible(self.quote, self.txid))

    def test_absence_failure_and_wrong_id(self):
        for key in ("tx", "receipt"):
            with patch.object(self, key, {}):
                self.assertFalse(trx.eligible(self.quote, self.txid))
        for change in ({"result": "FAILED"}, {"receipt": {"result": "REVERT"}}):
            with patch.dict(self.receipt, change):
                self.assertFalse(trx.eligible(self.quote, self.txid))
        with patch.dict(self.receipt, {"id": "ff"*32}), self.assertRaises(chain.Unavailable):
            trx.eligible(self.quote, self.txid)

    def test_contract_type_malformed_and_lookalike(self):
        c = self.tx["raw_data"]["contract"][0]
        with patch.dict(c, {"type": "TriggerSmartContract"}):
            self.assertFalse(trx.eligible(self.quote, self.txid))
        for change in ({"amount": True}, {"amount": "1234567"}, {"to_address": "42"+self.dest}):
            with patch.dict(self.value, change), self.assertRaises(chain.Unavailable):
                trx.eligible(self.quote, self.txid)
        with patch.dict(self.tx["raw_data"], {"contract": [c, copy.deepcopy(c)]}):
            self.assertFalse(trx.eligible(self.quote, self.txid))
