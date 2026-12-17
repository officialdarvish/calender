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
