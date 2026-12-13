import unittest
from unittest.mock import patch
from masi import paypal_sandbox as p

class PayPalFixtureTests(unittest.TestCase):
    def setUp(self):
        self.local={'id':'local','currency':'EUR','total':'28'}
        self.payload={'id':'REMOTE','intent':'CAPTURE','status':'COMPLETED','purchase_units':[{'custom_id':'local','payee':{'merchant_id':'M'},'amount':{'currency_code':'EUR','value':'28.00'},'payments':{'captures':[{'id':'CAP','status':'COMPLETED','final_capture':True,'amount':{'currency_code':'EUR','value':'28.00'}}]}}]}
    def test_default_disabled(self):
        with patch.dict('os.environ',{'MASI_PAYPAL_SANDBOX_ENABLED':'0'}):
            self.assertFalse(p.enabled())
            with self.assertRaises(PermissionError):p.config()
    def test_merchant_and_invoice(self):
        with self.assertRaises(ValueError):p.validate_order(self.payload,self.local,'OTHER','REMOTE')
        with self.assertRaises(ValueError):p.validate_order(self.payload,{**self.local,'id':'other'},'M','REMOTE')
        with self.assertRaises(ValueError):p.validate_order(self.payload,{**self.local,'total':'29'},'M','REMOTE')
    def test_capture_boundary_and_partial(self):
        cap=self.payload['purchase_units'][0]['payments']['captures'][0]
        with patch('masi.orders.settle_verified') as settle:
            cap['final_capture']=False
            p.settle_payload(None,self.local,self.payload,'REMOTE','M')
            self.assertTrue(settle.call_args.kwargs['force_review'])
            settle.reset_mock()
            cap['final_capture']=True
            cap['amount']['value']='27.00'
            p.settle_payload(None,self.local,self.payload,'REMOTE','M')
            self.assertEqual(settle.call_args.args[5],'27.00')
    def test_bad_webhook_never_settles(self):
        cfg={'WEBHOOK_ID':'id'}
        with patch.object(p,'config',return_value=cfg),patch.object(p,'token',return_value='Bearer fixture'),patch.object(p,'request',return_value={'verification_status':'FAILURE'}),patch.object(p,'settle_payload') as settle:
            with self.assertRaises(PermissionError):p.webhook(None,{}, {k:'fixture' for k in ('PAYPAL-AUTH-ALGO','PAYPAL-CERT-URL','PAYPAL-TRANSMISSION-ID','PAYPAL-TRANSMISSION-SIG','PAYPAL-TRANSMISSION-TIME')})
            settle.assert_not_called()
    def test_approval_host(self):
        with self.assertRaises(ValueError):p.approval_url({'links':[{'rel':'approve','href':'https://evil.example/'}]})
        self.assertEqual(p.approval_url({'links':[{'rel':'approve','href':'https://www.sandbox.paypal.com/checkoutnow?token=REMOTE'}]}),'https://www.sandbox.paypal.com/checkoutnow?token=REMOTE')
