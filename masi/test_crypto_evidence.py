import base64
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from PIL import Image, PngImagePlugin

from . import web


@override_settings(ALLOWED_HOSTS=['masienglish.ir','panel.masienglish.ir'],
                   SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class CryptoEvidenceTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg=override_settings(DATA_DIR=Path(tmp.name),SCHEDULE_DB=Path(tmp.name)/'schedule.sqlite3')
        cfg.enable()
        self.addCleanup(cfg.disable)
        U=get_user_model()
        self.alice=U.objects.create_user('alice')
        self.bob=U.objects.create_user('bob')
        self.staff=U.objects.create_user('staff',is_staff=True)
        self.owner=U.objects.create_superuser('owner')
        self.s=web.schedule()
        with self.s.write() as db:
            for pk in ('paid','late','cancelled','not-invoiced'):
                state,payment={'paid':('confirmed','paid'),'late':('expired','pending'),
                               'cancelled':('cancelled','pending'),'not-invoiced':('held','pending')}[pk]
                db.execute('INSERT INTO class_orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                           (pk,str(self.alice.pk),pk,'f',1,2,'USD','10','UTC','en',state,payment))
                if pk!='not-invoiced':
                    db.execute('INSERT INTO crypto_invoices(order_id,network,revision,destination,contract,decimals,units,created,nonce) VALUES(?,?,?,?,?,?,?,?,?)',
                               (pk,'tron',1,'dest','token',6,'10000000',1,'n'))

    def client_as(self,user=None,panel=False,csrf=False):
        result=Client(HTTP_HOST='panel.masienglish.ir' if panel else 'masienglish.ir',enforce_csrf_checks=csrf)
        if user: result.force_login(user)
        return result

    def test_attachment_access_idempotence_and_no_order_mutation(self):
        a=self.client_as(self.alice)
        b=self.client_as(self.bob)
        url='/api/orders/late/crypto/receipt'
        out=BytesIO()
        meta=PngImagePlugin.PngInfo()
        meta.add_text('private','private metadata marker')
        Image.new('RGB',(16,16)).save(out,'PNG',pnginfo=meta)
        payload={'attachment':{'data':base64.b64encode(out.getvalue()).decode()}}
        submit=lambda client,uri=url:client.post(uri,payload,content_type='application/json')
        self.assertIsNone(a.get(url).json()['receipt'])
        self.assertEqual(submit(self.client_as()).status_code,401)
        self.assertEqual(submit(self.client_as(self.alice,csrf=True)).status_code,403)
        self.assertEqual(submit(b).status_code,404)
        self.assertEqual(submit(a,'/api/orders/not-invoiced/crypto/receipt').status_code,404)
        self.assertEqual(submit(a,'/api/orders/cancelled/crypto/receipt').status_code,409)
        self.assertEqual(submit(a,'/api/orders/paid/crypto/receipt').status_code,200)
        with patch('masi.crypto_evidence.time.time',return_value=100):
            res=submit(a)
        self.assertEqual(res.status_code,200)
        receipt=res.json()['receipt']
        with patch('masi.crypto_evidence.time.time',return_value=200):
            self.assertEqual(submit(a).json()['receipt'],receipt)
        download=receipt['url']
        self.assertEqual(b.get(download).status_code,404)
        self.assertEqual(self.client_as(self.staff,panel=True).get(download).status_code,404)
        self.assertEqual(self.client_as(self.owner).get(download).status_code,404)
        self.assertEqual(self.client_as(self.owner,panel=True).get(download).status_code,200)
        result=a.get(download)
        self.assertEqual(result.status_code,200)
        self.assertIn('payment-receipt.png',result['Content-Disposition'])
        self.assertIn('no-store',result['Cache-Control'])
        self.assertNotIn(b'private metadata marker',result.content)
        with self.s.connect() as db:
            self.assertEqual(tuple(db.execute("SELECT state,payment_state FROM class_orders WHERE id='late'").fetchone()),('expired','pending'))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM bookings').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM crypto_checks').fetchone()[0],0)

    def test_reject_non_image(self):
        a=self.client_as(self.alice)
        res=a.post('/api/orders/late/crypto/receipt',{'attachment':{'data':base64.b64encode(b'<svg />').decode()}},content_type='application/json')
        self.assertEqual(res.status_code,400)
