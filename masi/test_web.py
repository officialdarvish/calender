from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings, Client
from .lifecycle import LifecycleSchedule
from .test_first_party_assets import SharedPresentationAssetTests  # collected by the HTTP CI job
from .test_classroom_media import ClassroomMedia  # collected by the HTTP CI job

@override_settings(ALLOWED_HOSTS=["masienglish.ir","panel.masienglish.ir"],SECURE_SSL_REDIRECT=False,SESSION_COOKIE_SECURE=False,CSRF_COOKIE_SECURE=False)
class BookingHTTPTests(TestCase):
    def setUp(self):
        env=patch.dict("os.environ",{"MASI_LEGACY_DIRECT_BOOKINGS_ENABLED":"1","MASI_ORDER_HOLDS_ENABLED":"0"})
        env.start()
        self.addCleanup(env.stop)
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.override=override_settings(SCHEDULE_DB=Path(self.temp.name)/"schedule.sqlite3")
        self.override.enable()
        self.addCleanup(self.override.disable)
        U=get_user_model()
        self.a=U.objects.create_user(username="a@example.test",password="test-password-123")
        self.b=U.objects.create_user(username="b@example.test",password="test-password-123")
        self.teacher=U.objects.create_user(username="t@example.test",password="test-password-123",is_staff=True)
        from .scheduling import TEHRAN
        self.start=datetime.combine(datetime.now(TEHRAN).date()+timedelta(days=2),datetime.min.time(),TEHRAN)+timedelta(hours=10)
        LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3").set_window(self.start,self.start+timedelta(hours=2),True)
    def client_as(self,user,host="masienglish.ir"):
        c=Client(HTTP_HOST=host)
        c.force_login(user)
        return c

    def test_trial_twenty_minute_http_flow_only(self):
        a=self.client_as(self.a)
        guest=Client(HTTP_HOST="masienglish.ir")
        day=self.start.date().isoformat()
        for uri, fields in [('/api/slots',{'day':day}),('/api/month',{'from':day,'to':day}),
                            ('/api/first-available',{})]:
            params={'duration':20, **fields}
            self.assertEqual(guest.get(uri,params).status_code,400,uri)
            self.assertEqual(guest.get(uri,{**params,'trial':1}).status_code,200,uri)
        d=a.get('/api/trial').json()
        self.assertEqual(d['duration'],20)
        payload=dict(start=self.start.isoformat(),zone='America/New_York',language='en',
                     answers={q['id']:q['options'][0] if q['options'] else 'English practice' for q in d['questions']})
        self.assertEqual(a.post('/api/trial/book',payload,content_type='application/json').status_code,201)
        rows=a.get('/api/bookings').json()['bookings']
        self.assertEqual((rows[0]['duration'],rows[0]['trial']),(20,True))
        self.assertEqual(a.get('/api/slots',{'day':day,'duration':20,'trial':1}).status_code,404)
        slots=guest.get('/api/slots',{'day':day,'duration':25}).json()['slots']
        self.assertEqual([x['status'] for x in slots[:2]],['reserved','free'])
        self.assertEqual(guest.get('/api/slots',{'day':day,'duration':20,'move_id':rows[0]['id']}).status_code,404)
    def test_booking_conflict_and_owner(self):
        a,b=self.client_as(self.a),self.client_as(self.b)
        body={"start":self.start.isoformat(),"duration":50,"token":"first"}
        res=a.post("/api/bookings",body,content_type="application/json")
        self.assertEqual(res.status_code,409)
        # Seed a historical booking using the core, not the retired purchase API.
        pk=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3").reserve(str(self.a.pk),"first",self.start,50)
        self.assertEqual(b.post("/api/bookings",{**body,"token":"second"},content_type="application/json").status_code,409)
        self.assertEqual(b.get("/api/bookings").json()["bookings"],[])
        self.assertEqual(b.post(f"/api/bookings/{pk}/cancel",{},content_type="application/json").status_code,404)
        self.assertEqual(a.post("/api/bookings",body,content_type="application/json").status_code,409)
    def test_role_host(self):
        self.assertEqual(self.client_as(self.a,"panel.masienglish.ir").get("/api/teacher/bookings").status_code,403)
        self.assertEqual(self.client_as(self.teacher).get("/api/teacher/bookings").status_code,404)
        self.assertEqual(self.client_as(self.teacher,"panel.masienglish.ir").get("/api/teacher/bookings").status_code,200)
    def test_csrf(self):
        c=Client(enforce_csrf_checks=True,HTTP_HOST="masienglish.ir")
        c.force_login(self.a)
        self.assertEqual(c.post("/api/bookings",{},content_type="application/json").status_code,403)

    def test_teacher_midnight_end(self):
        from .scheduling import TEHRAN
        day=(datetime.now(TEHRAN)+timedelta(days=3)).date()
        c=self.client_as(self.teacher,"panel.masienglish.ir")
        res=c.post("/api/teacher/window",{"day":day.isoformat(),"start_index":47,"end_index":48,"opened":True},content_type="application/json")
        self.assertEqual(res.status_code,200)
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        start=datetime.combine(day,datetime.min.time(),TEHRAN)+timedelta(hours=23,minutes=30)
        self.assertEqual(s.state(start,25),"free")
        self.assertEqual(s.state(start,50),"short")

    def test_prices_public_teacher_and_snapshot(self):
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        a=self.client_as(self.a)
        values={"25":{"amount":"12.50","currency":"USD"},"50":{"amount":"20","currency":"USD"}}
        self.assertEqual(a.post("/api/teacher/prices",values,content_type="application/json").status_code,404)
        self.assertEqual(self.client_as(self.a,"panel.masienglish.ir").post("/api/teacher/prices",values,content_type="application/json").status_code,403)
        self.assertEqual(t.post("/api/teacher/prices",values,content_type="application/json").status_code,200)
        q=Client(HTTP_HOST="masienglish.ir").get("/api/prices").json()["prices"]
        self.assertEqual(q["25"]["amount"],"12.5")
        body={"start":self.start.isoformat(),"duration":50,"token":"price-test","price_revision":q["50"]["revision"]}
        values["50"]["amount"]="21"
        t.post("/api/teacher/prices",values,content_type="application/json")
        from .pricing import PriceChanged
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        with self.assertRaises(PriceChanged) as stale:
            s.reserve(str(self.a.pk),"price-test",self.start,50,price_revision=body["price_revision"])
        self.assertEqual(stale.exception.quote["amount"],"21")
        s.reserve(str(self.a.pk),"price-test",self.start,50,price_revision=stale.exception.quote["revision"])
        values["50"]["amount"]="22"
        t.post("/api/teacher/prices",values,content_type="application/json")
        self.assertEqual(a.get("/api/bookings").json()["bookings"][0]["price"]["amount"],"21")

    def test_resend_after_failed_registration_and_reset(self):
        from django.core import mail
        from django.db import connection
        from urllib.parse import urlsplit,parse_qs
        from . import mail_queue
        from .scheduling import Schedule
        import os
        with override_settings(SMTP_CONFIGURED=True,EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            c=Client(HTTP_HOST="masienglish.ir")
            info={"email":"new@example.test","name":"New","password":"long-Secure-123!"}
            self.assertEqual(c.post("/api/register",info,content_type="application/json").status_code,202)
            u=get_user_model().objects.get(username=info["email"])
            self.assertFalse(u.is_active)
            with patch("masi.mail_transport.send",return_value=("retry","connection_unavailable")):
                self.assertEqual(mail_queue.run().get("pending"),1)
            with Schedule(Path(self.temp.name)/"schedule.sqlite3").write() as db:
                db.execute("DELETE FROM mail_limits")
            self.assertEqual(c.post("/api/resend",{"email":info["email"]},content_type="application/json").status_code,202)
            self.assertEqual(mail_queue.run(),{})
            with connection.cursor() as cur:
                cur.execute("UPDATE masi_auth_mail SET due=0 WHERE user_id=%s",[u.pk])
            self.assertEqual(mail_queue.run().get("accepted"),1)
            code=mail.outbox[-1].body.strip().splitlines()[-1]
            self.assertEqual(c.post("/api/verify",{"email":info["email"],"token":code,"password":info["password"]},content_type="application/json").status_code,200)
            self.assertEqual(c.post("/api/verify",{"email":info["email"],"token":code,"password":info["password"]},content_type="application/json").status_code,400)
            with connection.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM admin_events WHERE kind='account'")
                self.assertEqual(cur.fetchone()[0],1)
            with Schedule(Path(self.temp.name)/"schedule.sqlite3").write() as db:
                db.execute("DELETE FROM mail_limits")
            self.assertEqual(c.post("/api/forgot",{"email":info["email"]},content_type="application/json").status_code,202)
            self.assertEqual(mail_queue.run().get("accepted"),1)
            link=mail.outbox[-1].body.strip().splitlines()[-1]
            code=parse_qs(urlsplit(link).fragment)["reset"][0]
            values={"token":code,"password":"new-Secure-789!"}
            self.assertEqual(c.post("/api/reset-password",values,content_type="application/json").status_code,200)
            self.assertEqual(c.post("/api/reset-password",values,content_type="application/json").status_code,400)

    @override_settings(SMTP_CONFIGURED=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_pending_signup_retries_and_activates_only_claimants_password(self):
        from django.core import mail
        from django.db import connection
        from . import mail_queue
        from .scheduling import Schedule
        first, second = Client(HTTP_HOST="masienglish.ir"), Client(HTTP_HOST="masienglish.ir")
        Users=get_user_model()
        body={"email":"pending@example.test","name":"Pending"}
        email=body["email"]
        old_password,new_password="Legacy-secret-123!","Own-new-long-secret-4!"
        def post(c,path,form):
            return c.post("/api/"+path,form,content_type="application/json")
        def cooldown():
            with Schedule(Path(self.temp.name)/"schedule.sqlite3").write() as db:
                db.execute("UPDATE mail_limits SET stamp=stamp-61")
        def send(value):
            with patch("masi.mail_queue.secrets.randbelow",return_value=value):
                self.assertEqual(mail_queue.run(),{"accepted":1})
            return mail.outbox[-1].body.strip().splitlines()[-1]

        result=post(first,"register",{**body,"password":"never-stored-plaintext"})
        self.assertEqual(result.status_code,202)
        generic=result.json()
        self.assertEqual(post(second,"register",body).status_code,429)
        pending=Users.objects.get(username=email)
        self.assertFalse(pending.has_usable_password())
        # Simulate a legacy record where an earlier, attacker-controlled password was stored.
        pending.set_password(old_password)
        pending.save(update_fields=["password"])
        mail_queue.issue(pending,"register","en")
        old_code=send(82130761)
        cooldown()
        with connection.cursor() as cur:
            cur.execute("UPDATE masi_verification SET expires=0 WHERE user_id=%s",[pending.pk])
        retry=post(second,"register",{**body,"password":"must-not-replace-yet"})
        self.assertEqual((retry.status_code,retry.json()),(202,generic))
        pending.refresh_from_db()
        self.assertTrue(pending.check_password(old_password))
        self.assertFalse(pending.is_active)
        self.assertEqual(post(first,"resend",{"email":email}).status_code,429)
        cooldown()
        self.assertEqual(post(first,"resend",{"email":email}).json(),generic)
        new_code=send(82130762)
        self.assertEqual(len(mail.outbox),2)
        self.assertEqual(post(first,"verify",{"email":email,"token":old_code,"password":old_password}).status_code,400)
        self.assertEqual(post(first,"verify",{"email":email,"token":new_code}).status_code,400)
        self.assertEqual(post(second,"verify",{"email":email,"token":new_code,"password":new_password}).status_code,200)
        pending.refresh_from_db()
        self.assertTrue(pending.is_active and pending.check_password(new_password))
        self.assertFalse(pending.check_password(old_password))
        self.assertEqual(Users.objects.filter(username=email).count(),1)
        self.assertEqual(post(first,"login",{"email":email,"password":old_password}).status_code,401)
        self.assertEqual(post(second,"login",{"email":email,"password":new_password}).status_code,200)
        cooldown()
        self.assertEqual(post(first,"register",body).json(),generic)
        for inactive,staff in ((True,True),(True,False)):
            account=Users.objects.create_user(username=f"user-{staff}@example.test",
                 email=f"user-{staff}@example.test",is_staff=staff,is_active=not inactive)
            self.assertEqual(post(first,"register",{**body,"email":account.email}).json(),generic)
        self.assertEqual(mail_queue.run(),{})
        self.assertEqual(len(mail.outbox),2)

    @override_settings(SMTP_CONFIGURED=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_distinct_students_with_identical_name_receive_separate_verification(self):
        from django.core import mail
        from . import mail_queue
        client=Client(HTTP_HOST="masienglish.ir")
        name="Same Fixture Name"
        addresses=("same-name-one@example.test","same-name-two@example.test")
        for email in addresses:
            body={"email":email,"name":name,"password":"long-Secure-123!","lang":"en"}
            response=client.post("/api/register",body,content_type="application/json")
            self.assertEqual(response.status_code,202)
            user=get_user_model().objects.get(username=email)
            self.assertEqual(user.first_name,name)
            self.assertFalse(user.is_active)
        self.assertEqual(mail_queue.run().get("accepted"),2)
        received={message.to[0]:message for message in mail.outbox}
        self.assertEqual(set(received),set(addresses))
        for email in addresses:
            code=received[email].body.strip().splitlines()[-1]
            self.assertRegex(code,r"^[0-9]{8}$")
            response=client.post("/api/verify",{"email":email,"token":code,"password":"long-Secure-123!"},content_type="application/json")
            self.assertEqual(response.status_code,200)
            self.assertTrue(get_user_model().objects.get(username=email).is_active)

    @override_settings(SMTP_CONFIGURED=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_registration_studio_minimal_all_locales_without_remote_resources(self):
        from django.core import mail
        from django.db import connection
        from email import policy
        from email.parser import BytesParser
        from html.parser import HTMLParser
        from html import unescape
        from . import mail_queue, rose_letter
        from .extras import LANGS

        class Markup(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tags = []
            def handle_starttag(self, tag, attrs):
                self.tags.append((tag, dict(attrs)))

        self.assertEqual(set(rose_letter.COPY), set(LANGS))
        self.assertEqual(set(rose_letter.ACCOUNT), set(LANGS))
        for lang in LANGS:
            user = get_user_model().objects.create_user(
                f"rose-{lang}@example.test", f"rose-{lang}@example.test", is_active=False)
            mail_queue.issue(user, "register", lang)
        with patch("masi.mail_queue.secrets.randbelow", return_value=123456), patch("masi.mail_queue.now", return_value=mail_queue.now()) as now:
            self.assertEqual(mail_queue.run(), {"accepted": len(LANGS)})
            with connection.cursor() as cur:
                cur.execute("SELECT expires FROM masi_verification")
                self.assertEqual(cur.fetchall(), [(now.return_value + 900,)] * len(LANGS))
        for msg in mail.outbox:
            lang=msg.to[0].removeprefix("rose-").split("@", 1)[0]
            raw=BytesParser(policy=policy.default).parsebytes(msg.message().as_bytes())
            self.assertEqual(raw.get_content_type(), "multipart/mixed")
            alternatives, art = list(raw.iter_parts())
            self.assertEqual(alternatives.get_content_type(), "multipart/alternative")
            self.assertEqual(art.get_content_type(), "image/jpeg")
            self.assertEqual(art["Content-ID"], f"<{rose_letter.ART_CID}>")
            self.assertEqual(art.get_content_disposition(), "inline")
            self.assertLess(len(art.get_payload(decode=True)), 20000)
            self.assertTrue(art.get_payload(decode=True).startswith(b"\xff\xd8"))
            parts=list(alternatives.iter_parts())
            self.assertEqual([x.get_content_type() for x in parts], ["text/plain", "text/html"])
            plain, html = [x.get_content() for x in parts]
            subject, eyebrow, title, lead, expires, ignore, private, security = rose_letter.COPY[lang]
            self.assertEqual(str(raw["Subject"]), subject)
            self.assertNotIn("00123456", str(raw["Subject"]))
            self.assertNotIn(msg.to[0], html)
            self.assertNotIn("https://", plain)
            self.assertEqual(plain.strip().splitlines()[-1], "00123456")
            self.assertEqual(html.count("00123456"), 1)
            for content in [title, lead, expires, ignore, private, security]:
                self.assertIn(content, plain)
                self.assertIn(content, unescape(html))
            markup=Markup()
            markup.feed(html)
            self.assertEqual(markup.tags[0], ("html", {"lang":lang, "dir":"rtl" if lang in {"fa", "ar"} else "ltr"}))
            self.assertFalse(any(tag in {"a", "script", "iframe", "form", "input"} for tag, _ in markup.tags))
            self.assertEqual([attrs.get("src") for tag, attrs in markup.tags if tag == "img"],
                             [f"cid:{rose_letter.ART_CID}"])
            self.assertFalse(any({"background", "href"} & attrs.keys() for _, attrs in markup.tags))
            self.assertNotIn("https://", html)
            self.assertNotIn("url(", html)
            self.assertIn('bgcolor="#713e4b"', html)
            self.assertIn('bgcolor="#f4e4e6"', html)
            self.assertIn(rose_letter.ACCOUNT[lang], unescape(html))
            self.assertIn('<span dir="ltr">00123456</span>', html)
            self.assertLess(len(html.encode("utf-8")), 6000)
        public=Client(HTTP_HOST="masienglish.ir")
        reply=public.get("/brand/rose-letter-v1.jpg")
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply["Content-Type"], "image/jpeg")
        self.assertIn("public", reply["Cache-Control"])
        blob=b"".join(reply.streaming_content)
        self.assertTrue(blob.startswith(b"\xff\xd8"))
        self.assertLess(len(blob), 20000)
        self.assertEqual(Client(HTTP_HOST="panel.masienglish.ir").get("/brand/rose-letter-v1.jpg").status_code, 404)
        with override_settings(PUBLIC_HOST="not-a-valid@host.test"):
            html=rose_letter.prepare("unknown", "00123456", "fallback@example.test")[3]
            self.assertIn('<html lang="en" dir="ltr">', html)
            self.assertIn("00123456", html)
            self.assertNotIn("background-image", html)
            self.assertNotIn("https://", html)

    @override_settings(SMTP_CONFIGURED=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_rose_letter_does_not_change_reset_or_notification_confirmation_mail(self):
        from django.core import mail
        from . import mail_queue
        user=get_user_model().objects.create_user("plain@example.test", "plain@example.test")
        for kind in ("confirm", "reset"):
            mail_queue.issue(user, kind, "en")
            self.assertEqual(mail_queue.run(), {"accepted": 1})
            self.assertEqual(mail.outbox[-1].message().get_content_type(), "text/plain")
        self.assertIn("mode=resetcode#reset=", mail.outbox[-1].body)

    @override_settings(SMTP_CONFIGURED=False)
    def test_panel_sender_owner_credentials_and_mail_queue(self):
        from django.core import mail
        from urllib.parse import urlsplit, parse_qs
        from . import mail_queue, mail_transport, smtp_profile
        from django.core.mail.backends.locmem import EmailBackend
        directory=Path(self.temp.name)
        password="test-panel-password-123"
        user=get_user_model().objects.create_superuser("owner@example.test","owner@example.test",password)
        host="panel.masienglish.ir"
        endpoint="/settings/email/"
        panel=self.client_as(user,host)
        public=Client(HTTP_HOST="masienglish.ir")
        values={"action":"save","panel_password":password,"email":"sender@example.test",
                "app_password":"abcd efgh ijkl mnop","notifications":"on"}
        with override_settings(DATA_DIR=directory):
            self.assertEqual(self.client_as(user).get(endpoint).status_code,404)
            self.assertEqual(self.client_as(self.teacher,host).get(endpoint).status_code,403)
            self.assertEqual(Client(HTTP_HOST=host).get(endpoint).status_code,401)
            self.assertIn("no-store",panel.get(endpoint)["Cache-Control"])
            csrf=Client(HTTP_HOST=host,enforce_csrf_checks=True)
            csrf.force_login(user)
            self.assertEqual(csrf.post(endpoint,values).status_code,403)
            with patch("masi.mail_transport.probe",return_value="smtp_authentication") as probe:
                self.assertEqual(panel.post(endpoint,{**values,"panel_password":"wrong"}).status_code,403)
                probe.assert_not_called()
                self.assertEqual(panel.post(endpoint,values).status_code,422)
                self.assertIsNone(smtp_profile.read())
                probe.return_value=""
                page=panel.get(endpoint)
                self.assertContains(page,"csrfmiddlewaretoken")
                result=csrf.post(endpoint,values,HTTP_X_CSRFTOKEN=csrf.get(endpoint).cookies["csrftoken"].value)
                self.assertEqual(result.status_code,302)
                probe.assert_called_with({"email":"sender@example.test","password":"abcdefghijklmnop","notifications":True})
                probe.return_value="connection_unavailable"
                self.assertEqual(panel.post(endpoint,{**values,"email":"other@example.test"}).status_code,422)
            self.assertTrue(mail_transport.ready())
            self.assertTrue(mail_transport.notifications_ready())
            self.assertEqual(smtp_profile.path().stat().st_mode & 0o777,0o600)
            self.assertNotIn(b"abcdefghijklmnop",smtp_profile.path().read_bytes())
            with override_settings(SECRET_KEY="different-server-key"):
                self.assertFalse(mail_transport.ready())
            page=panel.get(endpoint)
            self.assertContains(page,"sender@example.test")
            self.assertNotContains(page,"abcdefghijklmnop")
            self.assertNotContains(page,"abcd efgh ijkl mnop")
            with patch("masi.mail_transport.get_connection",return_value=EmailBackend()) as conn:
                signup={"email":"verify@example.test","name":"Verify","password":"safe-password-123!"}
                self.assertEqual(public.post("/api/register",signup,content_type="application/json").status_code,202)
                self.assertEqual(mail_queue.run().get("accepted"),1)
                self.assertIn("sender@example.test",mail.outbox[-1].from_email)
                token=mail.outbox[-1].body.strip().splitlines()[-1]
                self.assertEqual(public.post("/api/verify",{"email":signup["email"],"token":token,"password":signup["password"]},content_type="application/json").status_code,200)
                with LifecycleSchedule(directory/"schedule.sqlite3").write() as db:
                    db.execute("DELETE FROM mail_limits")
                self.assertEqual(public.post("/api/forgot",{"email":signup["email"]},content_type="application/json").status_code,202)
                self.assertEqual(mail_queue.run().get("accepted"),1)
                self.assertIn("sender@example.test",mail.outbox[-1].from_email)
                self.assertTrue(parse_qs(urlsplit(mail.outbox[-1].body.strip().splitlines()[-1]).fragment).get("reset"))
                kwargs=conn.call_args.kwargs
                self.assertEqual((kwargs["host"],kwargs["port"],kwargs["use_tls"]),("smtp.gmail.com",587,True))
            self.assertEqual(panel.post(endpoint,{"action":"reset","panel_password":password}).status_code,302)
            self.assertIsNone(smtp_profile.read())
            self.assertFalse(mail_transport.ready())

    def test_calendar_month_and_own_move_exclusion(self):
        from .scheduling import TEHRAN
        a=self.client_as(self.a)
        b=self.client_as(self.b)
        day=self.start.astimezone(TEHRAN).date().isoformat()
        body={"start":self.start.isoformat(),"duration":50,"token":"own-move"}
        pk=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3").reserve(str(self.a.pk),body["token"],self.start,50,student_zone=body.get("zone"),language=body.get("language"))
        params={"day":day,"zone":"Asia/Tehran","duration":25}
        rows=b.get("/api/slots",params).json()["slots"]
        self.assertEqual(rows[0]["status"],"reserved")
        self.assertEqual(rows[1]["status"],"reserved")
        self.assertEqual(b.get("/api/slots",{**params,"move_id":pk}).status_code,404)
        own=a.get("/api/slots",{**params,"move_id":pk}).json()["slots"]
        self.assertEqual(own[0]["status"],"free")
        self.assertEqual(b.get("/api/month",{"from":day,"to":day,"zone":"Asia/Tehran","duration":25}).json()["days"][day],"free")

    def test_private_link_context_and_reminder(self):
        a,b=self.client_as(self.a),self.client_as(self.b)
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        body={"start":self.start.isoformat(),"duration":50,"token":"link","zone":"Asia/Shanghai","language":"zh"}
        pk=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3").reserve(str(self.a.pk),body["token"],self.start,50,student_zone=body.get("zone"),language=body.get("language"))
        endpoint=f"/api/teacher/bookings/{pk}/link"
        self.assertEqual(a.post(endpoint,{"url":"https://example.test/secret"},content_type="application/json").status_code,404)
        self.assertEqual(t.post(endpoint,{"url":"javascript:alert(1)"},content_type="application/json").status_code,400)
        self.assertEqual(t.post(endpoint,{"url":"https://example.test/secret"},content_type="application/json").status_code,200)
        row=a.get("/api/bookings").json()["bookings"][0]
        self.assertEqual(row["meeting_url"],"https://example.test/secret")
        self.assertEqual(row["zone"],"Asia/Shanghai")
        self.assertEqual(row["language"],"zh")
        self.assertEqual(b.get("/api/bookings").json()["bookings"],[])
        self.assertNotContains(b.get("/api/slots",{"day":self.start.date().isoformat(),"zone":"UTC"}),"secret")
        self.assertFalse(row["reminder_due"])
        self.assertEqual(a.post(f"/api/bookings/{pk}/cancel",{},content_type="application/json").status_code,200)
        self.assertIsNone(a.get("/api/bookings").json()["bookings"][0]["meeting_url"])

    def test_chat_is_private_and_close_is_idempotent(self):
        a,b=self.client_as(self.a),self.client_as(self.b)
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        m={"token":"one","body":"Private message A","topic":"schedule"}
        r=a.post("/api/chat",m,content_type="application/json")
        self.assertEqual(r.status_code,201)
        self.assertEqual(a.post("/api/chat",m,content_type="application/json").json()["id"],r.json()["id"])
        self.assertEqual(b.get("/api/chat").json()["messages"],[])
        self.assertEqual(b.get(f"/api/teacher/chat/{self.a.pk}").status_code,404)
        self.assertEqual(t.get(f"/api/teacher/chat/{self.a.pk}").json()["messages"][0]["body"],m["body"])
        first=a.post("/api/chat/close",{},content_type="application/json").json()["batch"]
        self.assertIsNotNone(first)
        self.assertIsNone(t.post(f"/api/teacher/chat/{self.a.pk}/close",{},content_type="application/json").json()["batch"])
        from .chat import claim_mail, finish_mail
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        one,two=claim_mail(s),claim_mail(s)
        self.assertEqual({one["recipient"],two["recipient"]},{"teacher","student"})
        self.assertNotIn(m["body"],str(one))
        finish_mail(s,first,one["recipient"],"uncertain")
        self.assertIsNone(claim_mail(s))
        a.post("/api/chat",{**m,"token":"two","body":"Next","topic":"next_step"},content_type="application/json")
        second=a.post("/api/chat/close",{},content_type="application/json").json()["batch"]
        self.assertNotEqual(first,second)
        self.assertEqual(claim_mail(s)["topics"],[{"sender":"student","topic":"next_step","count":1}])

    def test_global_ribbon_has_one_header_and_permission_scoped_navigation(self):
        guest=Client(HTTP_HOST="masienglish.ir")
        panel_guest=Client(HTTP_HOST="panel.masienglish.ir")
        student=self.client_as(self.a)
        teacher=self.client_as(self.teacher,"panel.masienglish.ir")
        owner_user=get_user_model().objects.create_superuser(username='ribbon-owner',email='ribbon-owner@example.test',password='fixture-owner-123')
        owner=self.client_as(owner_user,"panel.masienglish.ir")
        for client,paths in (
            (guest,["/","/en/","/fa/","/zh/","/tr/","/ru/","/uk/","/ar/","/en/articles/","/book","/chat"]+
             ["/login?mode="+mode for mode in ("signin","signup","verifycode","forgotpass","resetcode")]),
            (student,["/en/","/book","/classes","/chat","/crypto"]),
            (panel_guest,["/login"]),
            (teacher,["/","/chat","/articles/manage","/packages/manage"]),
            (owner,["/","/chat","/articles/manage","/packages/manage","/settings/email/","/backups/","/payments/crypto"]),
        ):
            for path in paths:
                response=client.get(path)
                self.assertEqual(response.status_code,200,path)
                self.assertContains(response,'<header class="ribbon"',count=1)
                self.assertContains(response,'id="ribbon-labels"',count=1)
        self.assertNotContains(guest.get("/login"),'id="loginNav"')
        self.assertNotContains(panel_guest.get("/login"),'id="logout"')
        self.assertNotContains(teacher.get("/"),'href="/settings/email/"')
        self.assertNotContains(teacher.get("/"),'href="/payments/crypto"')
        self.assertContains(owner.get("/"),'href="/settings/email/"')
        self.assertContains(student.get("/en/"),'href="/classes?lang=en"')
        self.assertNotContains(guest.get("/sitemap.xml"),'class="ribbon"')

    def test_guest_booking_and_chat_expose_noindex_to_crawlers(self):
        guest = Client(HTTP_HOST="masienglish.ir")
        rules = guest.get("/robots.txt").content.decode().splitlines()
        self.assertIn("Disallow: /api/", rules)
        self.assertIn("Disallow: /articles/manage", rules)
        sitemap = guest.get("/sitemap.xml")
        for path in ("/book", "/chat"):
            self.assertNotIn("Disallow: " + path, rules)
            self.assertNotContains(sitemap, path)
            response = guest.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["X-Robots-Tag"].replace(" ", ""), "noindex,nofollow")
            for directive in ("private", "no-store"):
                self.assertIn(directive, response.headers["Cache-Control"])

    @override_settings(DEBUG=False)
    def test_home_alias_redirects_preserve_queries_and_verification(self):
        guest=Client(HTTP_HOST="masienglish.ir")
        panel=Client(HTTP_HOST="panel.masienglish.ir")
        for lang in ("fa","en","zh","tr","ru","uk","ar"):
            for method in (guest.get,guest.head):
                response=method(f"/{lang}?utm_source=class%20link&ref=early")
                self.assertEqual(response.status_code,301)
                self.assertEqual(response.url,f"/{lang}/?utm_source=class%20link&ref=early")
            self.assertEqual(guest.get(f"/{lang}/").status_code,200)
            self.assertEqual(panel.get(f"/{lang}").status_code,404)
        self.assertEqual(guest.post("/fa").status_code,405)
        with patch.dict("os.environ",{"MASI_GOOGLE_VERIFICATION_FILE":"googleExample123.html"}):
            self.assertContains(guest.get("/googleExample123.html"),"google-site-verification: googleExample123.html")
            self.assertEqual(guest.get("/googleNotConfigured.html").status_code,404)

    @override_settings(DEBUG=False)
    def test_localized_generic_404_keeps_http_status(self):
        from .public import PAGE_MISSING
        guest=Client(HTTP_HOST="masienglish.ir")
        for lang,title in PAGE_MISSING.items():
            with self.subTest(lang=lang):
                page=guest.get(f"/{lang}/a-missing-page/example/")
                direction="rtl" if lang in ("fa","ar") else "ltr"
                self.assertContains(page, f'<html lang="{lang}" dir="{direction}">', status_code=404)
                self.assertContains(page, f'<h1>{title}</h1>', status_code=404)
                self.assertContains(page, f'href="/{lang}/support/"', status_code=404)
                self.assertEqual(page.headers["X-Robots-Tag"],"noindex")
        self.assertNotContains(guest.get("/api/not-a-route/"),'href="/en/support/"',status_code=404)
        panel=Client(HTTP_HOST="panel.masienglish.ir")
        self.assertNotContains(panel.get("/fa/not-a-route/"),'href="/fa/support/"',status_code=404)

    def test_public_articles_drafts_and_seo(self):
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        guest=Client(HTTP_HOST="masienglish.ir")
        panel_guest=Client(HTTP_HOST="panel.masienglish.ir")
        article={"lang":"en","slug":"test-lesson","group_key":"lesson-one","title":"Test article","description":"Example","body":"<script>unsafe</script>","image_url":"","alt":"","published":False}
        r=t.post("/api/teacher/articles",article,content_type="application/json")
        self.assertEqual(r.status_code,201)
        pk=r.json()["id"]
        self.assertEqual(guest.get("/en/articles/test-lesson/").status_code,404)
        self.assertNotContains(guest.get("/sitemap.xml"),"test-lesson")
        self.assertNotContains(guest.get("/sitemap.xml"),"/en/articles/")
        self.assertEqual(guest.get("/en/articles/").headers["X-Robots-Tag"],"noindex, follow")
        self.assertEqual(panel_guest.get("/articles/manage/preview/"+str(pk)).status_code,401)
        preview=t.get("/articles/manage/preview/"+str(pk))
        self.assertContains(preview,'<header class="ribbon"',count=1)
        self.assertContains(preview,'data-preview="1"')
        article.update(id=pk,published=True)
        self.assertEqual(t.post("/api/teacher/articles",article,content_type="application/json").status_code,201)
        page=guest.get("/en/articles/test-lesson/")
        self.assertContains(page,"&lt;script&gt;unsafe&lt;/script&gt;")
        self.assertContains(page,'<header class="ribbon"',count=1)
        self.assertContains(page,'rel="canonical" href="https://masienglish.ir/en/articles/test-lesson/"')
        self.assertContains(guest.get("/sitemap.xml"),"/en/articles/test-lesson/")
        self.assertContains(guest.get("/sitemap.xml"),"/en/articles/</loc>")
        index=guest.get("/en/articles/")
        self.assertNotIn("X-Robots-Tag",index.headers)
        self.assertNotContains(index,'hreflang="fa" href="https://masienglish.ir/fa/articles/"')
        self.assertNotContains(guest.get("/sitemap.xml"),"/chat")
        self.assertEqual(guest.get("/en/").status_code,200)
        self.assertEqual(guest.get("/book").status_code,200)
        self.assertEqual(panel_guest.get("/en/").status_code,404)
        self.assertContains(panel_guest.get("/robots.txt"),"Disallow: /")
        article["slug"]="changed"
        self.assertEqual(t.post("/api/teacher/articles",article,content_type="application/json").status_code,400)
        article.pop("id")
        article.update(lang="fa",slug="test-fa",title="نمونه")
        self.assertEqual(t.post("/api/teacher/articles",article,content_type="application/json").status_code,201)
        self.assertContains(guest.get("/en/articles/test-lesson/"),'hreflang="fa" href="https://masienglish.ir/fa/articles/test-fa/"')
        self.assertContains(guest.get("/fa/articles/test-fa/"),'hreflang="en" href="https://masienglish.ir/en/articles/test-lesson/"')
        self.assertContains(guest.get("/en/articles/"),'hreflang="fa" href="https://masienglish.ir/fa/articles/"')
        fa_id=next(x["id"] for x in t.get("/api/teacher/articles").json()["articles"] if x["lang"]=="fa")
        article.update(id=fa_id,published=False)
        self.assertEqual(t.post("/api/teacher/articles",article,content_type="application/json").status_code,201)
        self.assertNotContains(guest.get("/sitemap.xml"),"/fa/articles/")
        self.assertEqual(guest.get("/fa/articles/").headers["X-Robots-Tag"],"noindex, follow")
        self.assertNotContains(guest.get("/en/articles/"),'hreflang="fa" href="https://masienglish.ir/fa/articles/"')

    def test_new_checkout_default_closed_and_owner_only(self):
        a,b=self.client_as(self.a),self.client_as(self.b)
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        s.set_prices({"25":{"amount":"10","currency":"USD"},"50":{"amount":"20","currency":"USD"}})
        body={"start":self.start.isoformat(),"duration":50,"token":"legacy","price_revision":1}
        from . import packages
        with s.write() as db:
            vals={d:{k:None for k in group} for d,group in packages.prices(db).items()};vals['50']['10']='200';packages.set_prices(db,vals)
        group={"token":"order","package":{"duration":50,"count":10,"kind":"fixed","revision":1},"lessons":[self.start.isoformat()],"zone":"Asia/Tehran","language":"fa"}
        with patch.dict("os.environ",{"MASI_ORDER_HOLDS_ENABLED":"0","MASI_LEGACY_DIRECT_BOOKINGS_ENABLED":"0"}):
            self.assertEqual(a.post("/api/bookings",body,content_type="application/json").status_code,409)
            self.assertEqual(a.post("/api/orders",group,content_type="application/json").status_code,503)
        with patch.dict("os.environ",{"MASI_ORDER_HOLDS_ENABLED":"1","MASI_PAYPAL_SANDBOX_ENABLED":"0"}):
            self.assertEqual(a.post("/api/orders",group,content_type="application/json").status_code,503)
            self.assertEqual(s.state(self.start,25),"free")
        with patch.dict("os.environ",{"MASI_ORDER_HOLDS_ENABLED":"1","MASI_PAYPAL_SANDBOX_ENABLED":"1","MASI_PAYPAL_CLIENT_ID":"fixture","MASI_PAYPAL_CLIENT_SECRET":"fixture","MASI_PAYPAL_MERCHANT_ID":"fixture","MASI_PAYPAL_WEBHOOK_ID":"fixture"}):
            self.assertEqual(a.post("/api/bookings",body,content_type="application/json").status_code,409)
            old={**group,"lessons":[{"start":self.start.isoformat(),"duration":50,"price_revision":1}]};del old['package']
            self.assertEqual(a.post("/api/orders",old,content_type="application/json").status_code,400)
            r=a.post("/api/orders",group,content_type="application/json")
            self.assertEqual(r.status_code,201)
            pk=r.json()["id"]
            self.assertEqual(b.get("/api/orders/"+pk).status_code,404)
            self.assertEqual(b.post("/api/orders/"+pk+"/cancel",{},content_type="application/json").status_code,404)
            with patch.dict("os.environ",{"MASI_PAYPAL_SANDBOX_ENABLED":"0"}):
                self.assertEqual(a.post("/api/orders/"+pk+"/paypal",{},content_type="application/json").status_code,503)
            self.assertEqual(a.get("/api/bookings").json()["bookings"],[])

    def test_agreement_dual_consent_and_real_locmem_mail(self):
        import os
        from django.core import mail
        from .chat_mailer import run
        from .chat import claim_mail
        for u in (self.a,self.b,self.teacher):
            u.email=u.username
            u.save(update_fields=["email"])
        from . import mail_queue
        from django.db import connection
        mail_queue.initialize()
        for u in (self.a,self.teacher):
            with connection.cursor() as cur:
                cur.execute("INSERT OR REPLACE INTO masi_verified_address VALUES (%s,%s,%s)",[u.pk,mail_queue.address(u),mail_queue.now()])
            mail_queue.set_preference(u,'en',True)
        teacher_env=patch.dict(os.environ,{'MASI_TEACHER_EMAIL':self.teacher.email})
        teacher_env.start();self.addCleanup(teacher_env.stop)
        a,b=self.client_as(self.a),self.client_as(self.b)
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        ep=f"/api/teacher/chat/{self.a.pk}/agreement"
        def post(c,path,body):
            return c.post(path,body,content_type="application/json")
        m=post(a,"/api/chat",{"token":"private","body":"RAW PRIVATE CHAT NOT FOR EMAIL","topic":"homework"}).json()["id"]
        draft={"action":"propose","expected":None,"through":m,"summary":"Review unit 4","next_step":"Send exercise on Tuesday"}
        first=post(a,"/api/chat/agreement",draft).json()["proposal"]
        self.assertEqual(post(a,"/api/chat/agreement",draft).json()["proposal"]["id"],first["id"])
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        self.assertIsNone(claim_mail(s))
        self.assertEqual(post(a,"/api/chat/agreement",{"action":"approve","id":first["id"]}).status_code,409)
        self.assertEqual(post(a,"/api/chat/close",{}).status_code,409)
        self.assertEqual(post(b,"/api/chat/agreement",{"action":"approve","id":first["id"]}).status_code,404)
        self.assertIsNone(b.get("/api/chat/agreement").json()["proposal"])
        revised=post(t,ep,{**draft,"expected":first["id"],"next_step":"Send exercise on Wednesday"}).json()["proposal"]
        self.assertEqual(post(t,ep,{"action":"approve","id":first["id"]}).status_code,409)
        latest=post(a,"/api/chat",{"token":"new","body":"another private message","topic":"lesson"}).json()["id"]
        self.assertEqual(post(a,"/api/chat/agreement",{"action":"approve","id":revised["id"]}).status_code,409)
        final=post(t,ep,{**draft,"expected":revised["id"],"through":latest,"next_step":"Send exercise on Wednesday"}).json()["proposal"]
        payload={"action":"approve","id":final["id"]}
        batch=post(a,"/api/chat/agreement",payload).json()["batch"]
        self.assertEqual(post(a,"/api/chat/agreement",payload).json()["batch"],batch)
        self.assertIsNone(post(a,"/api/chat/close",{}).json()["batch"])
        with patch.dict(os.environ,{"MASI_NOTIFICATIONS_ENABLED":"1","MASI_SMTP_ENABLED":"1","MASI_SMTP_HOST":"fixture.invalid","MASI_TEACHER_EMAIL":self.teacher.email}),override_settings(SMTP_CONFIGURED=True,EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            self.assertEqual(run(s,send=True).get("accepted"),2)
            self.assertEqual(run(s,send=True).get("accepted",0),0)
            self.assertEqual(len(mail.outbox),2)
            self.assertEqual({tuple(m.to) for m in mail.outbox},{(self.a.email,),(self.teacher.email,)})
            for msg in mail.outbox:
                self.assertNotIn("Review unit 4",msg.body)
                self.assertNotIn("Send exercise on Wednesday",msg.body)
                self.assertIn("/chat?",msg.body)
                self.assertNotIn("RAW PRIVATE CHAT",msg.body)
                self.assertNotIn("another private message",msg.body)
                self.assertNotIn("Tuesday",msg.body)

    def test_reject_agreement_without_email(self):
        from .chat import claim_mail
        a=self.client_as(self.a)
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        m=a.post("/api/chat",{"token":"m","body":"private","topic":"lesson"},content_type="application/json").json()["id"]
        body={"action":"propose","expected":None,"through":m,"summary":"not agreed","next_step":"not agreed"}
        p=a.post("/api/chat/agreement",body,content_type="application/json").json()["proposal"]
        ep=f"/api/teacher/chat/{self.a.pk}/agreement"
        self.assertEqual(t.post(ep,{"action":"reject","id":p["id"]},content_type="application/json").status_code,200)
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        self.assertIsNone(claim_mail(s))
        self.assertEqual(t.post(ep,{"action":"approve","id":p["id"]},content_type="application/json").status_code,409)
        self.assertIsNone(a.get("/api/chat/agreement").json()["proposal"])

    def test_backup_owner_only_and_queue(self):
        from . import backup_control
        from django.contrib.auth import get_user_model
        owner=get_user_model().objects.create_superuser(username="owner@example.test",password="test-owner-password-123")
        admin=self.client_as(owner,"panel.masienglish.ir")
        self.assertEqual(self.client_as(self.a,"panel.masienglish.ir").get("/backups/").status_code,403)
        self.assertEqual(self.client_as(self.teacher,"panel.masienglish.ir").get("/backups/").status_code,403)
        self.assertEqual(self.client_as(owner).get("/backups/").status_code,404)
        self.assertEqual(Client(HTTP_HOST="panel.masienglish.ir").get("/backups/").status_code,401)
        with override_settings(DATA_DIR=Path(self.temp.name)), patch.object(backup_control,"report",return_value={"configured":True,"daily":False,"jobs":[],"last_restore":None}):
            self.assertContains(admin.get("/backups/"),"بکاپ و بازیابی")
            self.assertEqual(admin.get("/api/teacher/backup-status").status_code,200)
            self.assertEqual(admin.get("/backups/")["Cache-Control"],"private, no-store")
            self.assertEqual(admin.post("/backups/",{"action":"manual"}).status_code,302)
            self.assertEqual(admin.post("/backups/",{"action":"manual"}).status_code,302)
            self.assertEqual(len(backup_control.pending(Path(self.temp.name))),1)
            self.assertEqual(admin.post("/backups/",{"action":"untrusted-path"}).status_code,400)
            csrf=Client(enforce_csrf_checks=True,HTTP_HOST="panel.masienglish.ir")
            csrf.force_login(owner)
            self.assertEqual(csrf.post("/backups/",{"action":"manual"}).status_code,403)

    def test_backup_telegram_token_form_is_owner_only_and_enqueues_ciphertext(self):
        import os
        from django.contrib.auth import get_user_model
        from . import backup_control, backup_credentials
        owner=get_user_model().objects.create_superuser(username="backup-owner@example.test",password="test-owner-password-123")
        token="123456:synthetic_backup_token_only"
        admin=self.client_as(owner,"panel.masienglish.ir")
        report={"configured":False,"daily":False,"jobs":[],"last_restore":None,"credential_ready":True}
        directory=Path(self.temp.name)
        priv=directory/"private.pem"
        backup_credentials.publish_key(priv,directory)
        fields={"action":"telegram-credentials","telegram_token":token,"telegram_chat":"10001",
                "panel_password":"test-owner-password-123"}
        with override_settings(DATA_DIR=directory), patch.object(backup_control,"report",return_value=report), \
                patch.object(backup_credentials,"REPORT_ROOT",directory), patch.object(backup_credentials,"ROOT_UID",os.getuid()):
            csrf=Client(enforce_csrf_checks=True,HTTP_HOST="panel.masienglish.ir")
            csrf.force_login(owner)
            self.assertEqual(csrf.post("/backups/",fields).status_code,403)
            page=csrf.get("/backups/")
            self.assertContains(page,'name="telegram_token" type="password"')
            self.assertEqual(admin.post("/backups/",{"action":"manual"}).status_code,503)
            self.assertEqual(self.client_as(self.teacher,"panel.masienglish.ir").post("/backups/",fields).status_code,403)
            self.assertEqual(self.client_as(owner).post("/backups/",fields).status_code,404)
            self.assertEqual(admin.post("/backups/",{**fields,"panel_password":"wrong"}).status_code,403)
            self.assertIsNone(backup_credentials.pending(directory))
            response=csrf.post("/backups/",{**fields,"csrfmiddlewaretoken":csrf.cookies["csrftoken"].value})
            self.assertEqual(response.status_code,302)
            raw=backup_credentials.pending(directory)
            self.assertTrue(raw)
            self.assertNotIn(token,(directory/backup_control.QUEUE_NAME).read_bytes().decode("latin1"))
            self.assertEqual(backup_credentials.open_candidate(priv,raw),(token,10001))
            self.assertEqual(admin.post("/backups/",fields).status_code,409)
            self.assertNotContains(admin.get("/backups/"),token)
            self.assertNotContains(admin.get("/api/teacher/backup-status"),raw)

    def test_localized_teacher_intro_only_on_language_homes(self):
        from .teacher_intro import introduction
        from django.utils.html import escape
        from .public import LANGUAGE_NAMES, CODES
        from . import content, web
        from xml.etree import ElementTree as ET
        guest=Client(HTTP_HOST="masienglish.ir")
        panel=Client(HTTP_HOST="panel.masienglish.ir")
        before=guest.get("/sitemap.xml").content
        expected={"/"}|{"/"+l+s for l in LANGUAGE_NAMES for s in ("/","/meet-masi/","/support/","/privacy/")}
        self.assertEqual({e.text.removeprefix("https://masienglish.ir") for e in ET.fromstring(before).iter() if e.tag.endswith("}loc")},expected)
        for lang in LANGUAGE_NAMES:
            with self.subTest(lang=lang):
                home=guest.get("/"+lang+"/")
                self.assertContains(home,f'class="teacher-intro-cta" href="/{lang}/meet-masi/"')
                self.assertContains(home,'id="teacher-intro-title"')
                self.assertNotContains(home,'class="teacher-intro-card"')
                page=guest.get("/"+lang+"/meet-masi/")
                copy=introduction(lang)
                self.assertContains(page,'id="teacher-intro-title"')
                self.assertContains(page,copy["title"])
                for key in ("greeting","intro","detail","will_title","wont_title","closing","closing_detail"):
                    self.assertContains(page,escape(copy[key]))
                for item in copy["will"]+copy["wont"]:
                    self.assertContains(page,escape(item))
                self.assertContains(page,'class="teacher-intro-card"',count=4)
                for card in copy["cards"]:
                    self.assertContains(page,card["value"])
                    self.assertContains(page,card["label"])
                self.assertContains(page,'class="ri-btn" href="/book?trial=1&amp;lang='+lang+'"')
                self.assertContains(page,'rel="canonical" href="https://masienglish.ir/'+lang+'/meet-masi/"')
                self.assertContains(page,'<html lang="'+lang+'" dir="'+('rtl' if lang in ('fa','ar') else 'ltr')+'"')
                for other in LANGUAGE_NAMES:
                    self.assertContains(page,'rel="alternate" hreflang="'+CODES.get(other,other)+'" href="https://masienglish.ir/'+other+'/meet-masi/"')
                self.assertNotContains(guest.get("/"+lang+"/articles/"),'id="teacher-intro-title"')
                self.assertEqual(guest.get("/"+lang+"/articles/")["X-Robots-Tag"],"noindex, follow")
        self.assertContains(guest.get("/en/meet-masi/"),"A Little About Me")
        self.assertContains(guest.get("/en/meet-masi/"),"Learn real-life English")
        self.assertContains(guest.get("/en/meet-masi/"),"There will always be another tomorrow.")
        self.assertNotContains(guest.get("/"),'id="teacher-intro-title"')
        self.assertNotContains(guest.get("/book?lang=fa"),'id="teacher-intro-title"')
        self.assertNotContains(panel.get("/"),'id="teacher-intro-title"')
        content.save_profile(web.schedule(),{"lang":"en","intro":"Existing teacher profile text","telegram":"https://t.me/example"})
        custom=guest.get("/en/meet-masi/")
        self.assertContains(custom,"Existing teacher profile text")
        self.assertContains(custom,"https://t.me/example")
        self.assertContains(custom,'class="teacher-intro-card"',count=4)
        self.assertEqual(guest.get("/sitemap.xml").content,before)

    def test_student_navigation_and_first_available(self):
        from . import content,web
        from urllib.parse import urlsplit
        guest=Client(HTTP_HOST="masienglish.ir")
        panel=Client(HTTP_HOST="panel.masienglish.ir")
        self.assertEqual(panel.get("/login").status_code,200)
        self.assertEqual(panel.get("/classes").status_code,404)
        self.assertEqual(guest.get("/classes?lang=fa").url,"/login?next=classes&lang=fa")
        login=guest.get("/login?next=https://example.test&lang=fa")
        self.assertContains(login,'data-next="classes"')
        self.assertEqual(login["Cache-Control"],"private, no-store")
        self.assertContains(guest.get("/login?lang=fa"),'data-next="classes"')
        self.assertContains(guest.get("/en/meet-masi/"),'/login?lang=en&amp;next=classes&amp;mode=signin')
        self.assertContains(guest.get("/book?lang=fa"),'/login?lang=fa&amp;next=book&amp;mode=signin')
        self.assertContains(guest.get("/login?lang=fa&next=book"),'data-next="book"')
        self.assertNotContains(guest.get("/book"),'id="account"')
        self.assertNotContains(guest.get("/chat"),'id="form"')
        self.assertContains(guest.get("/chat"),'id="guestLogin"')
        student=self.client_as(self.a)
        self.assertEqual(student.get("/login?next=chat&lang=fa").url,"/chat?lang=fa")
        self.assertEqual(student.get("/login?next=book&lang=fa").url,"/book?lang=fa")
        self.assertEqual(student.get("/login?next=crypto&lang=fa").url,"/crypto?lang=fa")
        self.assertEqual(student.get("/login?lang=fa").url,"/classes?lang=fa")
        self.assertContains(student.get("/chat"),'id="form"')
        self.assertContains(student.get("/classes"),'id="mineRows"')
        d=guest.get("/api/first-available",{"duration":50,"zone":"Asia/Tehran","lang":"fa"}).json()
        self.assertEqual(d["first"]["day"],self.start.date().isoformat())
        self.assertEqual(d["search_days"],366)
        self.assertEqual(d["contacts"],[])
        s=web.schedule()
        with s.write() as db:db.execute("DELETE FROM availability")
        content.save_profile(s,{"lang":"fa","telegram":"https://example.test/not-telegram","whatsapp":"https://wa.me/123456789"})
        d=guest.get("/api/first-available",{"duration":25,"zone":"Asia/Tehran","lang":"fa"}).json()
        self.assertIsNone(d["first"])
        self.assertEqual(d["contacts"],[{"kind":"whatsapp","url":"https://wa.me/123456789"}])
        self.assertNotContains(guest.get("/fa/"),"https://example.test/not-telegram")
        self.assertContains(guest.get("/fa/"),"https://wa.me/123456789")
        self.assertNotContains(guest.get("/en/"),"Contact &amp; support")
        self.assertContains(guest.get("/en/articles/"),"No published articles yet.")
        self.assertNotContains(guest.get("/en/articles/"),"Choose a time that works for you.")

    def test_public_language_switch_is_header_only(self):
        for lang in ("en", "fa", "ar"):
            for suffix in ("", "meet-masi/", "privacy/", "support/"):
                with self.subTest(lang=lang, suffix=suffix):
                    res = self.client.get(f"/{lang}/{suffix}", HTTP_HOST="masienglish.ir")
                    self.assertEqual(res.status_code, 200)
                    html = res.content.decode()
                    self.assertIn('id="lang"', html)
                    head, rest = html.split("</head>", 1)
                    self.assertIn('hreflang="x-default"', head)
                    footer = rest.split("<footer", 1)[1].split("</footer>", 1)[0]
                    self.assertNotIn("<a lang=", footer)
                    self.assertIn(f'href="/{lang}/privacy/"', footer)
                    self.assertIn(f'href="/{lang}/support/"', footer)

    def test_public_support_privacy_trial_explainer_and_conditional_articles_nav(self):
        from . import content, web
        from .public import LANGUAGE_NAMES
        guest=Client(HTTP_HOST="masienglish.ir")
        panel=Client(HTTP_HOST="panel.masienglish.ir")
        self.assertNotContains(guest.get("/en/"),'id="articlesNav"')
        self.assertContains(guest.get("/en/"),'id="supportNav"')
        self.assertNotContains(guest.get("/en/"),'id="chatNav"')
        self.assertContains(self.client_as(self.a).get("/en/"),'id="chatNav"')
        page=guest.get("/en/support/")
        self.assertContains(page,'class="ms-help-inline ri-card"')
        self.assertContains(page,"Send us a message")
        self.assertNotContains(page,"Public contact options are not available right now.")
        self.assertNotContains(page,'id="ms-help-dialog"')
        self.assertContains(page,'href="/chat?lang=en"')
        self.assertContains(guest.get("/en/"),'<h2>What happens in a trial?</h2>')
        self.assertContains(guest.get("/en/"),'Good things start with a')
        self.assertNotContains(guest.get("/en/"),'Let’s talk.')
        self.assertContains(guest.get("/en/"),"try a short conversation activity")
        s=web.schedule()
        content.save_public_contact_settings(s,{"email":"teacher@example.test"})
        self.assertContains(guest.get("/en/support/"),'mailto:teacher@example.test')
        self.assertContains(guest.get("/fa/support/"),'mailto:teacher@example.test')
        content.save_public_contact_settings(s,{})
        self.assertNotContains(guest.get("/en/support/"),'mailto:teacher@example.test')
        for lang in LANGUAGE_NAMES:
            for kind in ("support","privacy"):
                response=guest.get(f"/{lang}/{kind}/")
                self.assertEqual(response.status_code,200)
                self.assertContains(response,f'rel="canonical" href="https://masienglish.ir/{lang}/{kind}/"')
                self.assertContains(response,f'href="/{lang}/privacy/"')
                self.assertEqual(panel.get(f"/{lang}/{kind}/").status_code,404)
        d={"lang":"en","slug":"en-only","title":"Test","description":"Example","body":"Example","published":False}
        d["id"]=content.save_article(s,d)
        self.assertNotContains(guest.get("/en/"),'id="articlesNav"')
        d["published"]=True
        content.save_article(s,d)
        self.assertContains(guest.get("/en/"),'id="articlesNav" data-r-route="articles">')
        self.assertContains(guest.get("/fa/"),'id="articlesNav" data-r-route="articles" hidden')
        d["published"]=False
        content.save_article(s,d)
        self.assertNotContains(guest.get("/en/"),'id="articlesNav"')

    def test_public_audit_contacts_fallback_and_share_metadata(self):
        from . import content, web
        from .public import LANGUAGE_NAMES
        guest=Client(HTTP_HOST="masienglish.ir")
        for lang in LANGUAGE_NAMES:
            for path in (f"/{lang}/support/", f"/{lang}/meet-masi/"):
                with self.subTest(path=path):
                    response=guest.get(path)
                    for value in ("mailto:masibbz@gmail.com", "https://t.me/Msmb3",
                                  "wxid_auuqcr0y8ckj22", 'class="contact-copy"'):
                        self.assertContains(response,value)
                    self.assertContains(response,'href="#masi-main"')
                    self.assertContains(response,'id="masi-main" tabindex="-1"')
                    self.assertContains(response,'property="og:image" content="https://masienglish.ir/brand/logo.webp"')
        with override_settings(PUBLIC_HOST="other.example.test"):
            self.assertEqual(content.public_contact_settings(web.schedule()),{"email":"","telegram":"","wechat":""})
        content.save_public_contact_settings(web.schedule(),{})
        self.assertNotContains(guest.get("/en/support/"),"mailto:masibbz@gmail.com")
        self.assertNotContains(guest.get("/en/meet-masi/"),"https://t.me/Msmb3")

    def test_auth_has_localized_heading_and_help_before_javascript(self):
        guest=Client(HTTP_HOST="masienglish.ir")
        import re
        for lang,title,direction in (("en","Student account","ltr"),("fa","حساب زبان‌آموز","rtl"),
                                     ("ar","حساب الطالب","rtl")):
            for mode in ("signin","signup","verifycode"):
                with self.subTest(lang=lang,mode=mode):
                    page=guest.get("/login",{"lang":lang,"mode":mode})
                    self.assertEqual(page["Cache-Control"],"private, no-store")
                    self.assertContains(page,f'<html lang="{lang}" dir="{direction}"')
                    self.assertRegex(page.content.decode(),r'<h1 id="pageTitle"[^>]*>'+re.escape(title)+r'</h1>')
                    self.assertContains(page,'id="auth-startup"')
                    self.assertContains(page,f'href="/{lang}/support/"')
                    self.assertContains(page,'href="#masi-main"')
                    self.assertContains(page,'id="masi-main" tabindex="-1"')

    def test_public_contacts_edit_once_all_languages_and_no_system_sender_change(self):
        from .public import LANGUAGE_NAMES
        from django.conf import settings
        from . import content,web
        student=self.client_as(self.a)
        teacher=self.client_as(self.teacher,"panel.masienglish.ir")
        guest=Client(HTTP_HOST="masienglish.ir")
        endpoint="/api/teacher/public-contacts"
        values={"email":"public-fixture@example.test","telegram":"@fixture_teacher","wechat":"wxid_fixture123"}
        before=settings.DEFAULT_FROM_EMAIL
        self.assertEqual(student.post(endpoint,values,content_type="application/json").status_code,404)
        self.assertEqual(teacher.post(endpoint,{**values,"email":"test@example.test?subject=bad"},content_type="application/json").status_code,400)
        self.assertEqual(teacher.post(endpoint,values,content_type="application/json").status_code,200)
        self.assertEqual(teacher.get(endpoint).json()["contacts"],{**values,"telegram":"fixture_teacher"})
        for lang in LANGUAGE_NAMES:
            page=guest.get("/"+lang+"/")
            self.assertContains(page,'href="mailto:public-fixture@example.test"')
            self.assertContains(page,'href="https://t.me/fixture_teacher"')
            self.assertContains(page,'dir="ltr" tabindex="0">wxid_fixture123</bdi>')
            self.assertNotContains(page,'href="wxid_fixture123"')
        self.assertEqual(settings.DEFAULT_FROM_EMAIL,before)
        self.assertEqual(teacher.post(endpoint,{"email":"","telegram":"","wechat":""},content_type="application/json").status_code,200)
        self.assertNotContains(guest.get("/fa/"),'id="public-contact-title"')

    def test_atomic_teacher_cell_conflict_and_no_partial_write(self):
        from .scheduling import TEHRAN
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        day=self.start.astimezone(TEHRAN).date().isoformat()
        def save(changes):
            return t.post('/api/teacher/window',{'day':day,'changes':changes},content_type='application/json')
        def cells():
            return t.get('/api/teacher/slots',{'day':day}).json()['slots']
        self.assertEqual(cells()[20]['state'],'open')
        self.assertEqual(save([{'index':20,'expected':'open','opened':False},{'index':24,'expected':'closed','opened':True}]).status_code,200)
        self.assertEqual(cells()[20]['state'],'closed')
        self.assertEqual(cells()[24]['state'],'open')
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        s.set_window(self.start,self.start+timedelta(hours=2),True)
        s.reserve(str(self.a.pk),'atomic-fixture',self.start,50)
        response=save([{'index':20,'expected':'open','opened':False},{'index':24,'expected':'open','opened':False}])
        self.assertEqual(response.status_code,409)
        self.assertEqual(response.json()['conflicts'],[{'index':20,'state':'reserved'}])
        self.assertEqual(cells()[21]['state'],'reserved')
        self.assertEqual(cells()[22]['state'],'open')
        self.assertEqual(cells()[24]['state'],'open')

    def test_admin_mail_owner_verified_and_atomic_events(self):
        from django.db import connection,transaction
        from django.core import mail
        from . import mail_queue,admin_mail,orders
        owner=get_user_model().objects.create_superuser(username='owner-notice',email='owner-notice@example.test',password='owner-fixture-123!')
        client=self.client_as(owner,"panel.masienglish.ir")
        path='/api/teacher/mail/admin'
        values={'recipient':True,'enabled':{k:True for k in ('account','booking','cancel','payment')},'lang':'en'}
        self.assertEqual(self.client_as(self.teacher,"panel.masienglish.ir").get(path).status_code,403)
        self.assertEqual(client.post(path,values,content_type='application/json').status_code,400)
        mail_queue.initialize()
        with connection.cursor() as c:
            c.execute("INSERT OR REPLACE INTO masi_verified_address VALUES (%s,%s,%s)",[owner.pk,mail_queue.address(owner),mail_queue.now()])
        self.assertEqual(client.post(path,values,content_type='application/json').status_code,200)
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        with override_settings(SMTP_CONFIGURED=True,EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            u=get_user_model().objects.create_user(username='event@example.test',email='event@example.test',first_name='Event',is_active=False)
            try:
                with transaction.atomic():
                    mail_queue.account_event(u)
                    raise RuntimeError('rollback')
            except RuntimeError:
                pass
            mail_queue.account_event(u);mail_queue.account_event(u)
            pk=s.reserve(str(self.a.pk),'event-1',self.start,25,student_zone='Europe/Berlin',language='en')
            self.assertEqual(s.reserve(str(self.a.pk),'event-1',self.start,25,student_zone='Europe/Berlin',language='en'),pk)
            s.cancel(str(self.a.pk),pk);s.cancel(str(self.a.pk),pk)
            prices=s.set_prices({'25':{'amount':'10'},'50':{'amount':'20'}})
            order=orders.create(s,str(self.a.pk),'paid-fixture',[{'start':(self.start+timedelta(minutes=30)).isoformat(),'duration':25,'price_revision':prices['25']['revision']}],'Europe/Berlin','en')
            self.assertEqual(orders.get(s,str(self.a.pk),order['id'])['state'],'held')
            orders.settle_verified(s,order['id'],'paypal','event-id','transaction-id','10','USD')
            orders.settle_verified(s,order['id'],'paypal','event-id','transaction-id','10','USD')
            self.assertEqual(admin_mail.run(s).get('accepted'),5)
            self.assertEqual(admin_mail.run(s).get('accepted',0),0)
            self.assertEqual(len(mail.outbox),5)
            self.assertTrue(all(m.to==[owner.email] for m in mail.outbox))
            self.assertTrue(any('Europe/Berlin' in m.body and 'Asia/Tehran' in m.body for m in mail.outbox))
            self.assertTrue(any('10 USD' in m.body and 'transaction-id' in m.body for m in mail.outbox))
            self.assertFalse(any('owner-fixture-123' in m.body for m in mail.outbox))

    def test_native_teacher_login_preserves_host_only_session(self):
        c=Client(HTTP_HOST="panel.masienglish.ir",enforce_csrf_checks=True)
        page=c.get('/login')
        self.assertEqual(page.status_code,200)
        token=c.cookies['csrftoken'].value
        response=c.post('/login',{'csrfmiddlewaretoken':token,'email':self.teacher.username,'password':'test-password-123','lang':'en'})
        self.assertEqual(response.status_code,302)
        self.assertEqual(c.cookies['sessionid']['domain'],'')
        self.assertEqual(c.get('/api/teacher/bookings').status_code,200)
        self.assertContains(c.get('/'), 'data-signed="1"')


    def test_owner_bsc_draft_does_not_change_live_ledger(self):
        from . import bsc_pool, crypto_chain
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        u=get_user_model().objects.create_superuser(username="pool-owner",email="owner@example.test",password="test-password-123")
        host="panel.masienglish.ir"
        owner=self.client_as(u,host)
        endpoint="/api/teacher/crypto"
        address="0x"+"ab"*20
        def post(c,addresses,revision=0):
            return c.post(endpoint,{"action":"stage_bsc","addresses":addresses,"revision":revision},content_type="application/json")
        for c in (Client(HTTP_HOST=host),self.client_as(self.a,host),self.client_as(self.teacher,host),self.client_as(u)):
            self.assertIn(c.get(endpoint).status_code,(401,403,404))
            self.assertIn(post(c,[address]).status_code,(401,403,404))
        self.assertContains(owner.get("/payments/crypto"),"BNB Smart Chain (BSC)")
        self.assertContains(owner.get("/payments/crypto"),crypto_chain.BSC_TOKEN)
        for values in ([address,"0x"+"AB"*20],["0x"+"0"*40],[crypto_chain.BSC_TOKEN],["not an address"],["0x"+"gg"*20]):
            self.assertEqual(post(owner,values).status_code,400,values)
        response=post(owner,["0x"+"AB"*20])
        self.assertEqual(response.status_code,200)
        info=response.json()['bsc_pool']
        self.assertEqual(info['draft'],{'revision':1,'addresses':[address]})
        self.assertEqual((info['enabled'],info['revision'],info['free'],info['addresses']),(0,0,0,[]))
        self.assertEqual(bsc_pool.availability_status(s),'disabled')
        self.assertEqual(post(owner,[],0).status_code,409)
        self.assertEqual(post(owner,[],1).json()['bsc_pool']['draft']['addresses'],[])
        # Adding new drafts never disables an already enabled pool or recycles an existing address.
        bsc_pool.configure(s,u.pk,{'operation':'add','addresses':[address],'revision':0,'enabled':False})
        with patch.dict("os.environ",{"MASI_BSC_RPC_URL":"https://fixture.invalid"}):
            with s.write() as db: db.execute("INSERT INTO bsc_monitor_health VALUES(1,?,100,100,'ok','')",(int(s._now(None)),))
            bsc_pool.configure(s,u.pk,{'operation':'switch','addresses':[],'revision':1,'enabled':True})
            self.assertEqual(post(owner,[address],2).status_code,409)
            info=post(owner,["0x"+"12"*20],2).json()['bsc_pool']
            self.assertEqual((info['enabled'],info['revision'],info['free']),(1,2,1))
            self.assertEqual(bsc_pool.availability_status(s),'available')
        with s.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM crypto_invoices").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM class_orders").fetchone()[0],0)

    def test_verified_email_preferences_do_not_enqueue_or_reverify(self):
        from django.db import connection
        from . import mail_queue
        self.a.email='verified@example.test'
        self.a.save(update_fields=['email'])
        mail_queue.initialize()
        with connection.cursor() as c:
            c.execute("INSERT OR REPLACE INTO masi_verified_address VALUES (%s,%s,%s)",
                      [self.a.pk,mail_queue.address(self.a),mail_queue.now()])
        site=self.client_as(self.a)
        with patch.object(mail_queue,'issue') as issue, patch.object(mail_queue,'verify') as verify:
            for body in ({'action':'request','lang':'en'},{'action':'verify','token':'01234567'}):
                response=site.post('/api/mail/preferences',body,content_type='application/json')
                self.assertEqual(response.status_code,200)
                self.assertTrue(response.json()['verified'])
            issue.assert_not_called(); verify.assert_not_called()
        response=site.post('/api/mail/preferences',{'action':'settings','lang':'en','enabled':True},content_type='application/json')
        self.assertTrue(response.json()['enabled'])

    def test_crypto_qr_refuses_expired_or_non_owner_and_reports_server_clock(self):
        from . import crypto, crypto_chain as chain, orders
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        contract,decimals=chain.TOKENS['tron']
        with patch.object(chain,'decimals',return_value=decimals):
            crypto.configure(s,1,dict(network='tron',enabled=True,
                destination=chain.from_raw('tron',bytes([4])*20),contract=contract,revision=0))
        price=s.set_prices({'25':{'amount':'10'},'50':{'amount':'20'}})['25']
        preliminary=orders.create(s,str(self.a.pk),'qr-expiration-fixture',
            [{'start':self.start.isoformat(),'duration':25,'price_revision':price['revision']}],'Asia/Tehran','en')
        pk=preliminary['id']
        endpoint='/api/orders/'+pk+'/crypto'
        guest=Client(HTTP_HOST='masienglish.ir')
        signin=guest.get('/crypto?order='+pk+'&lang=fa')
        self.assertEqual(signin['Location'],'/login?next=crypto&lang=fa')
        self.assertEqual(guest.session['masi_crypto_return'],pk)
        guest.force_login(self.a)
        self.assertEqual(guest.get('/crypto?lang=fa')['Location'],'/crypto?order='+pk+'&lang=fa')
        self.assertNotIn('masi_crypto_return',guest.session)
        site=self.client_as(self.a)
        issued=site.post(endpoint,{'action':'issue','network':'tron'},content_type='application/json')
        self.assertEqual(issued.status_code,200)
        state=issued.json()
        expires=state['order']['expires']
        self.assertEqual(expires,state['invoice']['created']+3600)
        self.assertIn('server_now',state)
        self.assertEqual(site.get(endpoint+'/qr').status_code,200)
        self.assertIn(self.client_as(self.b).get(endpoint+'/qr').status_code,(401,403,404))
        with patch.object(crypto,'clock',return_value=expires):
            self.assertEqual(site.get(endpoint+'/qr').status_code,404)
            self.assertEqual(site.get(endpoint).json()['order']['state'],'expired')
        self.assertEqual(site.get(endpoint+'/qr').status_code,404)

    def test_dedicated_bsc_receipt_and_owner_event_once(self):
        from django.db import connection
        from django.core import mail
        from . import mail_queue,crypto,crypto_receipt_mail,orders,bsc_pool,bsc_monitor,crypto_chain
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        self.a.email="a@example.test";self.a.save(update_fields=["email"])
        mail_queue.initialize()
        with connection.cursor() as c:
            c.execute("INSERT OR REPLACE INTO masi_verified_address VALUES (%s,%s,%s)",[self.a.pk,mail_queue.address(self.a),mail_queue.now()])
        price=s.set_prices({'25':{'amount':'1'},'50':{'amount':'2'}})
        o=orders.create(s,str(self.a.pk),'dedicated-receipt',[{'start':self.start.isoformat(),'duration':25,'price_revision':price['25']['revision']}],'Asia/Tehran','en')
        pk=o['id'];address='0x'+'11'*20;clock=int(s._now(None))
        with patch.dict("os.environ",{"MASI_BSC_RPC_URL":"https://fixture.invalid"}):
            bsc_pool.configure(s,1,{'operation':'add','addresses':[address],'revision':0,'enabled':False})
            with s.write() as db:db.execute("INSERT INTO bsc_monitor_health VALUES(1,?,100,100,'ok','')",(clock,))
            bsc_pool.configure(s,1,{'operation':'switch','addresses':[],'revision':1,'enabled':True})
            inv=crypto.issue(s,pk,str(self.a.pk),'bsc','masienglish.ir')['invoice']
        item={'index':0,'contract':crypto_chain.BSC_TOKEN,'sender':'0x'+'22'*20,'destination':address,'units':inv['units'],'txid':'f'*64}
        evidence={'state':'final','stamp':inv['created'],'logs':[item]}
        for _ in range(2):
            with s.write() as db:bsc_monitor.record_final(s,db,pk,item,evidence)
        with s.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM crypto_receipts").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM admin_events WHERE kind='payment'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0],1)
        with override_settings(SMTP_CONFIGURED=True,EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            crypto_receipt_mail.run(s);crypto_receipt_mail.run(s)
            self.assertEqual(len(mail.outbox),1)
            self.assertEqual(mail.outbox[0].to,[self.a.email])
            self.assertIn("1 USDT",mail.outbox[0].body)
        self.assertEqual(orders.get(s,str(self.a.pk),pk)['state'],'confirmed')

    def test_rose_atelier_assets_and_localized_home(self):
        guest=Client(HTTP_HOST='masienglish.ir')
        for lang in ('en','fa','zh','tr','ru','uk','ar'):
            page=guest.get(f'/{lang}/')
            self.assertContains(page,'ri-hero-grid atelier-hero')
            self.assertContains(page,f'/book?trial=1&amp;lang={lang}')
            self.assertContains(page,'/brand/assets/rose-studio-home-1080.webp')
        for width,limit in ((560,40000),(1080,110000)):
            response=guest.get(f'/brand/rose-atelier-{width}.webp')
            self.assertEqual(response.status_code,200)
            self.assertEqual(response['Content-Type'],'image/webp')
            self.assertLess(int(response['Content-Length']),limit)
            self.assertIn('max-age=',response['Cache-Control'])
            response.close()
        self.assertEqual(guest.get('/brand/rose-atelier-999.webp').status_code,404)
        for name,limit in (('home-560',65000),('home-1080',200000),
                           ('login-560',30000),('login-1080',80000),('desk-800',35000)):
            response=guest.get('/brand/assets/rose-studio-'+name+'.webp')
            self.assertEqual(response.status_code,200)
            self.assertEqual(response['Content-Type'],'image/webp')
            self.assertLess(int(response['Content-Length']),limit)
            response.close()
        self.assertNotContains(guest.get('/en/articles/'),'rose-studio-home-1080.webp')

    def test_trial_and_package_credits_http(self):
        from . import orders, packages
        a,b=self.client_as(self.a),self.client_as(self.b)
        t=self.client_as(self.teacher,'panel.masienglish.ir')
        guest=Client(HTTP_HOST='masienglish.ir')
        self.assertContains(guest.get('/en/'),'Book a free 20-minute trial')
        self.assertTrue(a.get('/api/trial?lang=en').json()['eligible'])
        trial={'start':self.start.isoformat(),'zone':'Asia/Tehran','language':'en','answers':{'goal':'Conversation','level':'B1','age':'Adult'}}
        self.assertEqual(guest.post('/api/trial/book',trial,content_type='application/json').status_code,401)
        self.assertEqual(a.post('/api/trial/book',trial,content_type='application/json').status_code,201)
        self.assertEqual(a.post('/api/trial/book',trial,content_type='application/json').status_code,409)
        self.assertNotContains(a.get('/en/'),'Book a free 20-minute trial')
        self.assertEqual(a.get('/api/packages/mine').json()['packages'],[])
        raw=t.get('/api/teacher/packages').json()['prices'];vals={d:{k:None for k in g} for d,g in raw.items()};vals['50']['10']='200'
        self.assertEqual(a.post('/api/teacher/packages',{'prices':vals},content_type='application/json').status_code,404)
        self.assertEqual(t.post('/api/teacher/packages',{'prices':vals},content_type='application/json').status_code,200)
        self.assertEqual(guest.get('/api/packages').json()['prices']['50']['10']['amount'],'200')
        self.assertEqual(t.get('/packages/manage').status_code,200)
        data={'token':'skip','package':{'duration':50,'count':10,'kind':'fixed','revision':1},'lessons':[],'zone':'Asia/Tehran','language':'en'}
        with patch('masi.web.paypal_sandbox.configured',return_value=True):
            r=b.post('/api/orders',data,content_type='application/json');self.assertEqual(r.status_code,201,r.content)
        o=r.json();self.assertEqual(o['total'],'200');self.assertEqual(b.get('/api/packages/mine').json()['packages'],[])
        s=LifecycleSchedule(Path(self.temp.name)/'schedule.sqlite3')
        orders.settle_verified(s,o['id'],'fixture','evt','ref','200','USD',now=datetime.now(timezone.utc))
        self.assertEqual(b.get('/api/packages/mine').json()['packages'][0]['remaining'],10)
        booking={'order_id':o['id'],'token':'use','start':(self.start+timedelta(minutes=30)).isoformat(),'zone':'Asia/Tehran','language':'en'}
        self.assertEqual(a.post('/api/packages/book',booking,content_type='application/json').status_code,404)
        self.assertEqual(b.post('/api/packages/book',booking,content_type='application/json').status_code,201)
        self.assertEqual(b.get('/api/packages/mine').json()['packages'][0]['remaining'],9)
        self.assertEqual(b.get('/api/bookings').json()['bookings'][0]['duration'],50)
