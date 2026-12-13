import unittest
from masi.ton_testnet import config,check_fixture
class TonContractTests(unittest.TestCase):
    def test_testnet_only_config_and_fixture_evidence(self):
        self.assertIsNone(config({}))
        data={"MASI_TON_TESTNET_ENABLED":"1","MASI_TON_NETWORK":"-3","MASI_TON_ASSET_KIND":"jetton","MASI_TON_ASSET_CODE":"TEST","MASI_TON_ASSET_DECIMALS":"6","MASI_TON_DESTINATION":"0:"+"a"*64,"MASI_TON_JETTON_MASTER":"0:"+"b"*64}
        for change in ({"MASI_TON_NETWORK":"-239"},{"MASI_TON_JETTON_MASTER":""},{"MASI_TON_DESTINATION":""}):
            with self.assertRaises(ValueError):config({**data,**change})
        cfg=config(data)
        invoice={"id":"fixture","units":1000000,"created":10,"expires":20}
        receipt={"chain":"-3","kind":"jetton","master":cfg.master,"destination":cfg.destination,"invoice":"fixture","units":1000000,"stamp":11,"final":True,"success":True,"tx_hash":"c"*64}
        self.assertEqual(check_fixture(cfg,invoice,receipt),"fixture_match")
        for change in ({"chain":"-239"},{"master":"wrong"},{"destination":"wrong"},{"invoice":"other"},{"units":999999},{"units":True},{"stamp":20},{"final":False},{"success":False},{"tx_hash":"bad"}):
            self.assertEqual(check_fixture(cfg,invoice,{**receipt,**change}),"review")
