from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, Client, override_settings
from . import support, support_profile, support_tick


@override_settings(ALLOWED_HOSTS=['masienglish.ir','panel.masienglish.ir'],
                   SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class SupportTest(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        cfg=override_settings(DATA_DIR=base,SCHEDULE_DB=base/'schedule.sqlite3')
        cfg.enable()
        self.addCleanup(cfg.disable)
        self.a=Client(HTTP_HOST='masienglish.ir',enforce_csrf_checks=True)

    def test_public_privacy_explains_support_relay_in_every_language(self):
        from django.utils.html import escape
        from .public_info import SUPPORT_PRIVACY
        from .public import LANGUAGE_NAMES
        self.assertEqual(set(SUPPORT_PRIVACY), set(LANGUAGE_NAMES))
        for lang in LANGUAGE_NAMES:
            with self.subTest(lang=lang):
                page=self.a.get(f'/{lang}/privacy/')
                title, notice=SUPPORT_PRIVACY[lang]
                self.assertContains(page, f'<h2>{escape(title)}</h2>')
                self.assertContains(page, f'<p>{escape(notice)}</p>')

    def test_guest_private_and_csrf(self):
        data={'request_id':'46b49afb-05fa-4f17-9860-cab9de5c049a','name':'Test','email':'visitor@example.test','subject':'Question','text':'<b>hello</b>'}
        self.assertEqual(self.a.post('/api/support',data,content_type='application/json').status_code,403)
        csrf=self.a.get('/api/support').json()['csrf']
        res=self.a.post('/api/support',data,content_type='application/json',HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(res.status_code,201)
        ticket=res.json()['ticket_id']
        self.assertEqual(self.a.post('/api/support',data,content_type='application/json',HTTP_X_CSRFTOKEN=csrf).json()['ticket_id'],ticket)
        self.assertEqual(len(self.a.get('/api/support').json()['tickets'][0]['messages']),1)
        b=Client(HTTP_HOST='masienglish.ir')
        self.assertEqual(b.get('/api/support').json()['tickets'],[])
        self.assertEqual(b.post('/api/support',{'ticket_id':ticket,'text':'wrong owner'},content_type='application/json').status_code,404)
        self.assertEqual(self.a.get('/api/support').json()['tickets'][0]['messages'][0]['text'],'<b>hello</b>')
        teacher=Client(HTTP_HOST='panel.masienglish.ir')
        self.assertEqual(teacher.get('/teacher/support/').status_code,401)
        teacher.force_login(get_user_model().objects.create_user('staff',is_staff=True))
        self.assertEqual(teacher.post('/teacher/support/',{'action':'close','ticket_id':ticket}).status_code,403)
        teacher.force_login(get_user_model().objects.create_user('t',is_staff=True,is_superuser=True))
        self.assertEqual(teacher.post('/teacher/support/',{'action':'close','ticket_id':ticket}).status_code,302)
        self.assertEqual(self.a.post('/api/support',{'ticket_id':ticket,'text':'closed'},content_type='application/json',HTTP_X_CSRFTOKEN=csrf).status_code,409)

    def test_telegram_bound_reply_and_encrypted_config(self):
        token='12345:'+'a'*32
        support_profile.write(token,'1234')
        self.assertNotIn(token.encode(),support_profile.path().read_bytes())
        self.assertEqual(support_profile.read()['token'],token)
        support_profile.write(token,'1234',enabled=False)
        with patch.object(support_tick,'api') as api:
            support_tick.run()
            api.assert_not_called()
        support_profile.write(token,'1234')
        s=support.prepare()
        with s.write() as db:
            db.execute("INSERT INTO support_tickets(id,owner,subject,created) VALUES('t','g','q',1)")
            db.execute("INSERT INTO support_messages(ticket_id,role,text,created) VALUES('t','visitor','hello',1)")
        replies=[]
        def fixture(_token,method,payload):
            if method=='getUpdates':return list(replies)
            if method=='getChat':return {'id':1234,'type':'private'}
            self.assertEqual(method,'sendMessage')
            self.assertNotIn('parse_mode',payload)
            return {'message_id':9}
        def update(number,sender,reference):
            return {'update_id':number,'message':{'chat':{'type':'private','id':1234},'from':{'id':sender},
                    'reply_to_message':{'message_id':reference},'text':'reply on site'}}
        with patch.object(support_tick,'api',side_effect=fixture):
            support_tick.run()
            replies.extend([update(1,111,9),update(2,1234,100),update(3,1234,9)])
            support_tick.run()
            support_tick.run()
        with s.connect() as db:
            self.assertEqual([x['role'] for x in db.execute('SELECT role FROM support_messages ORDER BY id')],['visitor','staff'])

    def test_screenshot_is_private_and_validated(self):
        import base64
        from io import BytesIO
        from PIL import Image, PngImagePlugin

        out=BytesIO()
        meta=PngImagePlugin.PngInfo()
        meta.add_text('private_metadata','hidden marker')
        Image.new('RGB',(16,16)).save(out,'PNG',pnginfo=meta)
        small=base64.b64encode(out.getvalue()).decode()
        headers={'content_type':'application/json','HTTP_X_CSRFTOKEN':self.a.get('/api/support').json()['csrf']}
        request={'name':'Guest','email':'visitor@example.test','subject':'Screenshot','text':'My screenshot'}
        send=lambda blob: self.a.post('/api/support',{**request,'attachment':{'data':blob}},**headers)
        self.assertEqual(send(base64.b64encode(b'<svg />').decode()).status_code,400)
        self.assertEqual(send('x'*700000).status_code,400)
        wide=BytesIO()
        Image.new('RGB',(3000,1600)).save(wide,'PNG')
        self.assertEqual(send(base64.b64encode(wide.getvalue()).decode()).status_code,400)
        res=send(small)
        self.assertEqual(res.status_code,201)
        image=res.json()['tickets'][0]['messages'][0]['attachment']
        self.assertEqual(image['type'],'image/png')
        url=image['url']
        foreign=Client(HTTP_HOST='masienglish.ir')
        self.assertEqual(foreign.get(url).status_code,404)
        owner=Client(HTTP_HOST='panel.masienglish.ir')
        self.assertEqual(owner.get(url).status_code,404)
        owner.force_login(get_user_model().objects.create_user('support-owner',is_staff=True,is_superuser=True))
        self.assertEqual(owner.get(url).status_code,200)
        same=self.a.get(url)
        self.assertEqual(same.status_code,200)
        self.assertEqual(same['Content-Disposition'],'attachment; filename="support-screenshot.png"')
        self.assertEqual(same['X-Content-Type-Options'],'nosniff')
        self.assertIn('no-store',same['Cache-Control'])
        self.assertNotIn(b'hidden marker',same.content)

    def test_support_faq_is_public_but_quick_reply_is_private(self):
        owner=Client(HTTP_HOST='panel.masienglish.ir')
        owner.force_login(get_user_model().objects.create_superuser('owner','owner@example.test','safe-test-password'))
        from . import support_content
        from django.http import QueryDict
        form=QueryDict('question_en_1=How&answer_en_1=Use%20the%20calendar&hours_en=Weekdays&reply_1=Secret%20template')
        support_content.save(support.prepare(),form)
        public=self.a.get('/api/support/content?lang=tr')
        self.assertEqual(public.status_code,200)
        self.assertNotContains(public,'Secret template')
        self.assertEqual(public.json(),{'faq':[{'question':'How','answer':'Use the calendar'}],'hours':'Weekdays'})

    def test_support_email_requires_verified_consent_and_no_message_body(self):
        from django.db import connection
        from . import support_mail,mail_queue
        user=get_user_model().objects.create_user('verified','verified@example.test','safe-test-password')
        self.assertIsNone(support_mail.consent(user))
        mail_queue.initialize()
        now=mail_queue.now()
        with connection.cursor() as c:
            c.execute('INSERT INTO masi_verified_address VALUES (%s,%s,%s)',[user.pk,mail_queue.address(user),now])
        self.assertTrue(support_mail.consent(user))
        self.a.force_login(user)
        csrf=self.a.get('/api/support').json()['csrf']
        response=self.a.post('/api/support',{'name':'Test','email':'untrusted@example.test','subject':'private subject',
            'text':'private question','email_alert':True,'locale':'en'},content_type='application/json',HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code,201)
        tid=response.json()['ticket_id']
        schedule=support.prepare()
        with schedule.write() as db:
            db.execute("INSERT INTO support_messages(ticket_id,role,text,created) VALUES(?,'staff','private answer',?)",(tid,now-90))
        with patch.object(support_mail.mail_transport,'notifications_ready',return_value=True), patch.object(
            support_mail.mail_transport,'send',return_value=('accepted','')) as send:
            support_mail.run(schedule)
            support_mail.run(schedule)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[2],user.email)
            self.assertNotIn('private',' '.join(send.call_args.args))
